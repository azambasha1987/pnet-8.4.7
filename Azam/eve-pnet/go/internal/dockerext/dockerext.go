package dockerext

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"eve-pnet/internal/common"
)

const DefaultDockerSock = "/var/run/docker.sock"

var (
	imageRepoRe  = regexp.MustCompile(`^[a-z0-9][a-z0-9._:/-]{0,127}$`)
	imageTagRe   = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$`)
	containerRe  = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`)
)

// Client talks directly to /var/run/docker.sock using HTTP over UNIX domain socket
// so commits, streaming .tar/.tar.zst exports/imports, and image listings require zero CLI scraping.
type Client struct {
	sockPath   string
	httpClient *http.Client
}

// NewClient initializes a UNIX-socket Docker Engine client.
func NewClient(sockPath string) *Client {
	if sockPath == "" {
		sockPath = DefaultDockerSock
	}
	tr := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, "unix", sockPath)
		},
		MaxIdleConns:    8,
		IdleConnTimeout: 30 * time.Second,
	}
	return &Client{
		sockPath:   sockPath,
		httpClient: &http.Client{Transport: tr},
	}
}

// ValidateImageRef checks repo and tag syntax safely (disallowing shell/path traversal).
func ValidateImageRef(repo, tag string) (string, string, error) {
	repo = strings.ToLower(strings.TrimSpace(repo))
	tag = strings.TrimSpace(tag)
	if tag == "" {
		tag = "latest"
	}
	if !imageRepoRe.MatchString(repo) || strings.Contains(repo, "..") {
		return "", "", errors.New("invalid Docker repository name")
	}
	if !imageTagRe.MatchString(tag) {
		return "", "", errors.New("invalid Docker tag")
	}
	return repo, tag, nil
}

// ValidateContainerName validates a running or stopped container identifier.
func ValidateContainerName(name string) (string, error) {
	name = strings.TrimSpace(name)
	if !containerRe.MatchString(name) {
		return "", errors.New("invalid container identifier")
	}
	return name, nil
}

// ListImages returns images from Docker Engine /images/json.
func (c *Client) ListImages(ctx context.Context) ([]map[string]any, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://docker/images/json", nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		return nil, fmt.Errorf("docker list images failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(b)))
	}
	var imgs []map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&imgs); err != nil {
		return nil, err
	}
	return imgs, nil
}

// ListContainers returns all containers via /containers/json?all=1.
func (c *Client) ListContainers(ctx context.Context) ([]map[string]any, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://docker/containers/json?all=1", nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return nil, fmt.Errorf("docker list containers failed (%d)", resp.StatusCode)
	}
	var ctrs []map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&ctrs); err != nil {
		return nil, err
	}
	return ctrs, nil
}

// Commit commits a running or stopped container as repo:tag, optionally generating/signing
// a matching PNETLab YAML template if tier ("standard"|"privileged"|"dind") is requested.
func (c *Client) Commit(ctx context.Context, container, repo, tag, comment, tier string) (string, error) {
	ctr, err := ValidateContainerName(container)
	if err != nil {
		return "", err
	}
	cleanRepo, cleanTag, err := ValidateImageRef(repo, tag)
	if err != nil {
		return "", err
	}
	q := url.Values{}
	q.Set("container", ctr)
	q.Set("repo", cleanRepo)
	q.Set("tag", cleanTag)
	if comment != "" {
		q.Set("comment", comment)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://docker/commit?"+q.Encode(), nil)
	if err != nil {
		return "", err
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 8192))
	if resp.StatusCode >= 300 {
		return "", fmt.Errorf("docker commit failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(body)))
	}
	var res struct {
		ID string `json:"Id"`
	}
	_ = json.Unmarshal(body, &res)

	if tier != "" {
		if err := EnsureTemplateForImage(cleanRepo, tier); err != nil {
			return res.ID, err
		}
	}
	return res.ID, nil
}

func deriveTemplateStem(repo string) string {
	clean := strings.Trim(strings.ToLower(strings.TrimSpace(repo)), "/")
	if clean == "" {
		return ""
	}
	// Preserve namespace prefix when present to avoid org1/app vs org2/app collisions.
	clean = strings.ReplaceAll(clean, "/", "_")
	clean = strings.ReplaceAll(clean, ":", "_")
	stem := strings.Map(func(r rune) rune {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') || r == '_' || r == '-' {
			return r
		}
		return '_'
	}, clean)
	return strings.Trim(stem, "_-")
}

// EnsureTemplateForImage creates a clean PNETLab YAML template for custom Docker images
// and signs free-form privileged/dind templates with pnetlab-template-sign so execd accepts them.
func EnsureTemplateForImage(repo, tier string) error {
	stem := deriveTemplateStem(repo)
	if stem == "" {
		return errors.New("cannot derive template name")
	}

	var yml strings.Builder
	yml.WriteString("---\n")
	yml.WriteString("# eve-pnet custom template\n")
	yml.WriteString("type: docker\n")
	yml.WriteString(fmt.Sprintf("name: %s\n", stem))
	yml.WriteString(fmt.Sprintf("description: Custom Docker (%s)\n", repo))
	yml.WriteString("icon: Dockerserver-1.png\n")
	yml.WriteString("ethernet: 4\n")
	yml.WriteString("console: telnet\n")
	yml.WriteString("cpulimit: 1\n")
	yml.WriteString("cpu: 1\n")
	switch tier {
	case "dind":
		yml.WriteString("ram: 2048\n")
		yml.WriteString("dock_args: --privileged --cap-add=SYS_ADMIN --net=none\n")
	case "privileged":
		yml.WriteString("ram: 1024\n")
		yml.WriteString("dock_args: --cap-add=NET_ADMIN --cap-add=NET_RAW --net=none\n")
	case "", "standard":
		// Standard unprivileged template needs no dock_args signature in docker-template-manifest.sha256.
		yml.WriteString("ram: 1024\n")
	default:
		return fmt.Errorf("invalid docker template tier: %q", tier)
	}

	wroteAny := false
	for _, dir := range []struct {
		platform string
		path     string
	}{
		{"intel", filepath.Join(common.TemplatesIntel, stem+".yml")},
		{"amd", filepath.Join(common.TemplatesAmd, stem+".yml")},
	} {
		// Refuse overwriting stock PNETLab templates on collision (e.g. linux).
		if cur, rerr := os.ReadFile(dir.path); rerr == nil && !strings.Contains(string(cur), "# eve-pnet custom template") {
			return fmt.Errorf("refusing to overwrite existing non-custom template %s", dir.path)
		}
		if err := common.AtomicWriteFile(dir.path, []byte(yml.String()), 0o644); err != nil {
			return fmt.Errorf("write %s: %w", dir.path, err)
		}
		wroteAny = true
		if tier == "privileged" || tier == "dind" {
			if out, serr := exec.Command("/opt/unetlab/scripts/pnetlab-template-sign", dir.platform+"/"+stem+".yml").CombinedOutput(); serr != nil {
				return fmt.Errorf("pnetlab-template-sign %s/%s.yml failed: %w (%s)", dir.platform, stem, serr, strings.TrimSpace(string(out)))
			}
		}
	}
	if !wroteAny {
		return errors.New("no template directories written")
	}
	return nil
}

// ImageExists verifies that imageRef exists in local Docker Engine before streaming headers.
func (c *Client) ImageExists(ctx context.Context, imageRef string) error {
	imageRef = strings.TrimSpace(imageRef)
	if imageRef == "" || strings.ContainsAny(imageRef, ";|&`$\\\"'\r\n\t ") {
		return errors.New("invalid image reference")
	}
	u := fmt.Sprintf("http://docker/images/%s/json", url.PathEscape(imageRef))
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return err
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 2048))
		return fmt.Errorf("docker image %s not found (%d): %s", imageRef, resp.StatusCode, strings.TrimSpace(string(b)))
	}
	return nil
}

// StreamExport writes an image tarball directly from /images/<ref>/get to dst,
// optionally streaming through `zstd -T2 -3` for 50-70% smaller .tar.zst archives at zero full-buffer RAM.
func (c *Client) StreamExport(ctx context.Context, imageRef string, useZstd bool, dst io.Writer) error {
	if err := c.ImageExists(ctx, imageRef); err != nil {
		return err
	}
	u := fmt.Sprintf("http://docker/images/%s/get", url.PathEscape(strings.TrimSpace(imageRef)))
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return err
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		return fmt.Errorf("docker export failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(b)))
	}

	buf := make([]byte, 32*1024)
	if !useZstd {
		_, err = io.CopyBuffer(dst, resp.Body, buf)
		return err
	}
	zcmd := exec.CommandContext(ctx, "zstd", "-T2", "-3", "-q", "-c")
	zcmd.Stdin = resp.Body
	zcmd.Stdout = dst
	return zcmd.Run()
}

// StreamImport loads a .tar or .tar.zst stream directly into Docker Engine (/images/load)
// without buffering the full image in memory.
func (c *Client) StreamImport(ctx context.Context, useZstd bool, src io.Reader) error {
	var loadBody io.Reader = src
	var waitFn func() error
	var zcancel context.CancelFunc
	var pr *io.PipeReader

	if useZstd {
		var zctx context.Context
		zctx, zcancel = context.WithCancel(ctx)
		var pw *io.PipeWriter
		pr, pw = io.Pipe()
		zcmd := exec.CommandContext(zctx, "zstd", "-d", "-q", "-c")
		zcmd.Stdin = src
		zcmd.Stdout = pw
		if err := zcmd.Start(); err != nil {
			zcancel()
			_ = pr.Close()
			_ = pw.Close()
			return fmt.Errorf("start zstd decompressor: %w", err)
		}
		done := make(chan error, 1)
		go func() {
			err := zcmd.Wait()
			_ = pw.CloseWithError(err)
			done <- err
		}()
		defer func() {
			zcancel()
			_ = pr.Close()
		}()
		loadBody = pr
		waitFn = func() error { return <-done }
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://docker/images/load?quiet=1", loadBody)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/x-tar")
	resp, err := c.httpClient.Do(req)
	if err != nil {
		if zcancel != nil {
			zcancel()
		}
		if pr != nil {
			_ = pr.Close()
		}
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		// Unblock zstd immediately if Docker rejected the request without draining loadBody.
		if zcancel != nil {
			zcancel()
		}
		if pr != nil {
			_ = pr.Close()
		}
		if waitFn != nil {
			_ = waitFn()
		}
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		return fmt.Errorf("docker load failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(b)))
	}
	if waitFn != nil {
		if zerr := waitFn(); zerr != nil {
			return fmt.Errorf("zstd decompression failed: %w", zerr)
		}
	}
	// Docker Engine /images/load returns HTTP 200 with JSON stream {"error":...} on corrupt tarballs.
	dec := json.NewDecoder(io.LimitReader(resp.Body, 1<<20))
	for {
		var msg struct {
			Error       string `json:"error"`
			ErrorDetail struct {
				Message string `json:"message"`
			} `json:"errorDetail"`
		}
		if derr := dec.Decode(&msg); derr != nil {
			if errors.Is(derr, io.EOF) {
				break
			}
			break
		}
		if em := strings.TrimSpace(msg.Error); em != "" {
			return fmt.Errorf("docker load stream error: %s", em)
		}
		if em := strings.TrimSpace(msg.ErrorDetail.Message); em != "" {
			return fmt.Errorf("docker load stream error: %s", em)
		}
	}
	return nil
}

// SyncToSatellite streams imageRef compressed via zstd over SSH to a Satellite host's Docker engine.
func (c *Client) SyncToSatellite(ctx context.Context, imageRef, satHost string) error {
	imageRef = strings.TrimSpace(imageRef)
	satHost = strings.TrimSpace(satHost)
	if imageRef == "" || satHost == "" || strings.ContainsAny(satHost, ";|&`$\\\"' \t\r\n@") || strings.HasPrefix(satHost, "-") {
		return errors.New("invalid satellite host or image ref")
	}
	if net.ParseIP(satHost) == nil && strings.Contains(satHost, ":") {
		return errors.New("invalid satellite host")
	}
	pr, pw := io.Pipe()
	sshArgs := []string{"-o", "BatchMode=yes", "-o", "ConnectTimeout=10"}
	var knownFiles []string
	if _, err := os.Stat("/root/.ssh/known_hosts"); err == nil {
		knownFiles = append(knownFiles, "/root/.ssh/known_hosts")
	}
	if _, kErr := os.Stat("/etc/pnetlab/cluster/known_hosts"); kErr == nil {
		knownFiles = append(knownFiles, "/etc/pnetlab/cluster/known_hosts")
	}
	if len(knownFiles) > 0 {
		sshArgs = append(sshArgs, "-o", "UserKnownHostsFile="+strings.Join(knownFiles, " "), "-o", "StrictHostKeyChecking=yes")
	}
	sshArgs = append(sshArgs, "root@"+satHost, "zstd -dc | docker load")
	sshCmd := exec.CommandContext(ctx, "ssh", sshArgs...)
	sshCmd.Stdin = pr
	errCh := make(chan error, 1)
	go func() {
		out, err := sshCmd.CombinedOutput()
		if err != nil {
			msg := strings.TrimSpace(string(out))
			if strings.Contains(msg, "rrsync") {
				msg += " (cluster SSH key is rrsync-restricted; authorize /root/.ssh/id_ed25519.pub on the satellite for docker load, or use Export/Import .tar.zst)"
			}
			errCh <- fmt.Errorf("satellite %s load failed: %w (%s)", satHost, err, msg)
		} else {
			errCh <- nil
		}
	}()

	exportErr := c.StreamExport(ctx, imageRef, true, pw)
	_ = pw.CloseWithError(exportErr)
	sshErr := <-errCh
	if exportErr != nil {
		return exportErr
	}
	if sshErr != nil {
		return sshErr
	}
	return c.syncCustomTemplateToSatellite(ctx, imageRef, satHost)
}

func (c *Client) syncCustomTemplateToSatellite(ctx context.Context, imageRef, satHost string) error {
	repo := imageRef
	if idx := strings.LastIndex(repo, ":"); idx > strings.LastIndex(repo, "/") {
		repo = repo[:idx]
	}
	stem := deriveTemplateStem(repo)
	if stem == "" {
		return nil
	}
	src := filepath.Join(common.TemplatesIntel, stem+".yml")
	b, err := common.ReadFileLimit(src, 64<<10)
	if err != nil || !strings.Contains(string(b), "# eve-pnet custom template") {
		return nil
	}
	scpHost := satHost
	if ip := net.ParseIP(satHost); ip != nil && ip.To4() == nil {
		scpHost = "[" + satHost + "]"
	}
	for _, dstDir := range []string{common.TemplatesIntel, common.TemplatesAmd} {
		if out, serr := exec.CommandContext(ctx, "scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
			src, fmt.Sprintf("root@%s:%s/%s.yml", scpHost, dstDir, stem)).CombinedOutput(); serr != nil {
			return fmt.Errorf("scp template to %s failed: %w (%s)", satHost, serr, strings.TrimSpace(string(out)))
		}
	}
	if out, serr := exec.CommandContext(ctx, "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
		"root@"+satHost, fmt.Sprintf("/opt/unetlab/scripts/pnetlab-template-sign intel/%s.yml && /opt/unetlab/scripts/pnetlab-template-sign amd/%s.yml", stem, stem)).CombinedOutput(); serr != nil {
		return fmt.Errorf("remote template sign on %s failed: %w (%s)", satHost, serr, strings.TrimSpace(string(out)))
	}
	return nil
}
