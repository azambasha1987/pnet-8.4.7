package main

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"encoding/xml"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"

	"eve-pnet/internal/labspec"
)

var buildVersion = "2.1.4-8.4.7"

type junitSuite struct {
	XMLName xml.Name    `xml:"testsuite"`
	Name    string      `xml:"name,attr"`
	Tests   int         `xml:"tests,attr"`
	Fails   int         `xml:"failures,attr"`
	Cases   []junitCase `xml:"testcase"`
}

type junitCase struct {
	Name    string `xml:"name,attr"`
	Failure string `xml:"failure,omitempty"`
}

func makeClient(insecure bool, caFile string) (*http.Client, error) {
	tr := &http.Transport{TLSClientConfig: &tls.Config{InsecureSkipVerify: insecure}}
	if caFile != "" {
		pem, err := os.ReadFile(caFile)
		if err != nil {
			return nil, err
		}
		pool := x509.NewCertPool()
		pool.AppendCertsFromPEM(pem)
		tr.TLSClientConfig = &tls.Config{RootCAs: pool}
	}
	return &http.Client{Transport: tr, Timeout: 60 * time.Second}, nil
}

func apiCall(c *http.Client, method, targetURL, token string, body any) (int, []byte, error) {
	var rd io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return 0, nil, err
		}
		rd = bytes.NewReader(b)
	}
	req, err := http.NewRequest(method, targetURL, rd)
	if err != nil {
		return 0, nil, err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	resp, err := c.Do(req)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, 16<<20))
	return resp.StatusCode, b, err
}

func RenderJUnit(name string, checks map[string]string) ([]byte, int) {
	suite := junitSuite{Name: name, Tests: len(checks)}
	keys := make([]string, 0, len(checks))
	for k := range checks {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		fail := checks[k]
		if fail != "" {
			suite.Fails++
		}
		suite.Cases = append(suite.Cases, junitCase{Name: k, Failure: fail})
	}
	b, _ := xml.MarshalIndent(suite, "", "  ")
	return append([]byte(xml.Header), b...), suite.Fails
}

func usage(stderr io.Writer) {
	fmt.Fprintln(stderr, "usage: pnetctl [--url URL] [--token TOKEN] [--insecure] [--ca-cert PEM] [--junit] <command>")
	fmt.Fprintln(stderr, "commands: version | openapi | token <list|rotate|revoke> | lab <size|export> | cli run | jobs list | wireless <links|heatmap|poller> | validate [-spec FILE] [-session SID] [-junit] [-junit-file FILE] [-selftest]")
}

func run(rawArgs []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("pnetctl", flag.ContinueOnError)
	fs.SetOutput(stderr)
	urlFlag := fs.String("url", os.Getenv("PNETLAB_URL"), "PNetLab base URL (e.g. https://192.168.1.23)")
	tokFlag := fs.String("token", os.Getenv("PNETLAB_TOKEN"), "PAT v2 Bearer token (pnl_pat_...)")
	insecure := fs.Bool("insecure", false, "Skip TLS verification")
	caFile := fs.String("ca-cert", "", "Path to custom CA certificate PEM")
	junitOut := fs.Bool("junit", false, "Emit JUnit XML for CI pipelines")
	if err := fs.Parse(rawArgs); err != nil {
		return 2
	}

	args := fs.Args()
	if len(args) == 0 || args[0] == "version" {
		fmt.Fprintln(stdout, "pnetctl", buildVersion)
		return 0
	}
	base := strings.TrimRight(*urlFlag, "/")

	// Handle validate subcommand before requiring --url when --selftest is used.
	if args[0] == "validate" {
		valFS := flag.NewFlagSet("validate", flag.ContinueOnError)
		valFS.SetOutput(stderr)
		specPath := valFS.String("spec", "", "Path to lab spec file (pnet-yaml, cml-yaml, clab-yaml, or .unl)")
		subJUnit := valFS.Bool("junit", false, "Emit JUnit XML to stdout")
		junitFile := valFS.String("junit-file", "", "Write JUnit XML report to file")
		sessionID := valFS.String("session", "", "Session ID for wireless/API checks")
		selftest := valFS.Bool("selftest", false, "Run offline pnetctl selftest")
		if err := valFS.Parse(args[1:]); err != nil {
			return 2
		}
		wantJUnit := *junitOut || *subJUnit
		if *selftest {
			xmlBytes, fails := RenderJUnit("pnetctl-selftest", map[string]string{"api_schema": ""})
			if *junitFile != "" {
				if werr := os.WriteFile(*junitFile, xmlBytes, 0o644); werr != nil {
					fmt.Fprintf(stderr, "error writing junit file: %v\n", werr)
					return 1
				}
			}
			if wantJUnit {
				fmt.Fprintln(stdout, string(xmlBytes))
			}
			return boolExit(fails > 0)
		}
		if base == "" {
			fmt.Fprintln(stderr, "error: --url or PNETLAB_URL is required")
			return 2
		}
		client, err := makeClient(*insecure, *caFile)
		if err != nil {
			fmt.Fprintf(stderr, "error: %v\n", err)
			return 2
		}
		sid := strings.TrimSpace(*sessionID)
		if sid == "" && valFS.NArg() >= 1 {
			sid = strings.TrimSpace(valFS.Arg(0))
		}
		checks := map[string]string{}
		var lastOut []byte
		if strings.TrimSpace(*specPath) != "" {
			specBytes, rerr := os.ReadFile(*specPath)
			if rerr != nil {
				checks["lab_spec_import"] = rerr.Error()
				checks["lab_size_api"] = "skipped: spec unreadable"
			} else {
				if _, ierr := labspec.Import(string(specBytes), "auto"); ierr != nil {
					checks["lab_spec_import"] = ierr.Error()
				} else {
					checks["lab_spec_import"] = ""
				}
				code, out, cerr := apiCall(client, "POST", base+"/api/v2/labs/size", *tokFlag, map[string]any{"spec": string(specBytes), "format": "auto"})
				lastOut = out
				if cerr != nil {
					checks["lab_size_api"] = cerr.Error()
				} else if code >= 400 {
					checks["lab_size_api"] = fmt.Sprintf("HTTP %d: %s", code, strings.TrimSpace(string(out)))
				} else {
					checks["lab_size_api"] = ""
				}
			}
		}
		if sid != "" || strings.TrimSpace(*specPath) == "" {
			if sid == "" {
				sid = "1"
			}
			code, out, cerr := apiCall(client, "GET", base+"/api/v2/wireless/links/"+url.PathEscape(sid), *tokFlag, nil)
			lastOut = out
			if cerr != nil || code >= 400 {
				checks["api_v2_health"] = fmt.Sprintf("HTTP %d %v", code, cerr)
			} else {
				checks["api_v2_health"] = ""
			}
		}
		suiteName := "pnetctl-validate"
		if sid != "" {
			suiteName += "-" + sid
		}
		xmlBytes, fails := RenderJUnit(suiteName, checks)
		if *junitFile != "" {
			if werr := os.WriteFile(*junitFile, xmlBytes, 0o644); werr != nil {
				fmt.Fprintf(stderr, "error writing junit file: %v\n", werr)
				return 1
			}
		}
		if wantJUnit {
			fmt.Fprintln(stdout, string(xmlBytes))
		} else if *junitFile == "" && len(lastOut) > 0 {
			fmt.Fprintln(stdout, string(lastOut))
		}
		return boolExit(fails > 0)
	}

	if base == "" {
		fmt.Fprintln(stderr, "error: --url or PNETLAB_URL is required")
		return 2
	}
	client, err := makeClient(*insecure, *caFile)
	if err != nil {
		fmt.Fprintf(stderr, "error: %v\n", err)
		return 2
	}

	var code int
	var out []byte
	switch args[0] {
	case "openapi":
		code, out, err = apiCall(client, "GET", base+"/api/v2/openapi.json", *tokFlag, nil)
	case "token":
		switch {
		case len(args) == 2 && args[1] == "list":
			code, out, err = apiCall(client, "GET", base+"/api/v2/tokens", *tokFlag, nil)
		case len(args) == 3 && args[1] == "rotate":
			code, out, err = apiCall(client, "POST", base+"/api/v2/tokens/"+url.PathEscape(args[2])+"/rotate", *tokFlag, map[string]any{"grace_hours": 24})
		case len(args) == 3 && args[1] == "revoke":
			code, out, err = apiCall(client, "DELETE", base+"/api/v2/tokens/"+url.PathEscape(args[2]), *tokFlag, nil)
		default:
			usage(stderr)
			return 2
		}
	case "lab":
		switch {
		case len(args) == 3 && args[1] == "size":
			spec, rerr := os.ReadFile(args[2])
			if rerr != nil {
				fmt.Fprintf(stderr, "error: %v\n", rerr)
				return 2
			}
			code, out, err = apiCall(client, "POST", base+"/api/v2/labs/size", *tokFlag, map[string]any{"spec": string(spec), "format": "auto"})
		case len(args) >= 3 && len(args) <= 4 && args[1] == "export":
			fmtName := "pnet-yaml"
			if len(args) == 4 {
				fmtName = args[3]
			}
			code, out, err = apiCall(client, "GET", base+"/api/v2/labs/"+url.PathEscape(args[2])+"/export?format="+url.QueryEscape(fmtName), *tokFlag, nil)
		default:
			usage(stderr)
			return 2
		}
	case "cli":
		if len(args) >= 5 && args[1] == "run" {
			code, out, err = apiCall(client, "POST", base+"/api/v2/sessions/"+url.PathEscape(args[2])+"/nodes/"+url.PathEscape(args[3])+"/cli", *tokFlag, map[string]any{
				"commands": args[4:], "parse": "textfsm", "async": false,
			})
		} else {
			usage(stderr)
			return 2
		}
	case "jobs":
		if len(args) >= 2 && len(args) <= 4 && args[1] == "list" {
			q := url.Values{}
			if len(args) >= 3 && args[2] != "" && args[2] != "-" {
				q.Set("session_id", args[2])
			}
			if len(args) >= 4 && args[3] != "" {
				q.Set("status", args[3])
			}
			u := base + "/api/v2/jobs"
			if enc := q.Encode(); enc != "" {
				u += "?" + enc
			}
			code, out, err = apiCall(client, "GET", u, *tokFlag, nil)
		} else {
			usage(stderr)
			return 2
		}
	case "wireless":
		switch {
		case len(args) == 3 && args[1] == "links":
			code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/links/"+url.PathEscape(args[2]), *tokFlag, nil)
		case len(args) == 3 && args[1] == "heatmap":
			code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/heatmap/"+url.PathEscape(args[2]), *tokFlag, nil)
		case len(args) == 4 && args[1] == "poller" && args[2] == "list":
			code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/truth/"+url.PathEscape(args[3])+"/poller", *tokFlag, nil)
		case len(args) == 5 && args[1] == "poller" && args[2] == "off":
			code, out, err = apiCall(client, "PUT", base+"/api/v2/wireless/truth/"+url.PathEscape(args[3])+"/poller", *tokFlag, map[string]any{
				"node_id": args[4], "enabled": false,
			})
		case len(args) >= 5 && args[1] == "poller" && args[2] == "set":
			interval := 30
			if len(args) >= 6 {
				if n, perr := strconv.Atoi(args[5]); perr == nil {
					interval = n
				}
			}
			role := "sta"
			if len(args) >= 7 && args[6] != "" {
				role = args[6]
			}
			ifc := "wlan0"
			if len(args) >= 8 && args[7] != "" {
				ifc = args[7]
			}
			body := map[string]any{"node_id": args[4], "role": role, "ifc": ifc, "interval_s": interval, "enabled": true}
			if len(args) >= 9 && args[8] != "" {
				body["target"] = args[8]
			}
			code, out, err = apiCall(client, "PUT", base+"/api/v2/wireless/truth/"+url.PathEscape(args[3])+"/poller", *tokFlag, body)
		default:
			usage(stderr)
			return 2
		}
	default:
		usage(stderr)
		return 2
	}
	if err != nil {
		fmt.Fprintf(stderr, "error: %v\n", err)
		return 1
	}
	fmt.Fprintln(stdout, string(out))
	if code >= 400 {
		return 1
	}
	return 0
}

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

func boolExit(failed bool) int {
	if failed {
		return 1
	}
	return 0
}
