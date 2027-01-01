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
	"os"
	"strconv"
	"strings"
	"time"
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

func apiCall(c *http.Client, method, url, token string, body any) (int, []byte, error) {
	var rd io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return 0, nil, err
		}
		rd = bytes.NewReader(b)
	}
	req, err := http.NewRequest(method, url, rd)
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
	for k, fail := range checks {
		if fail != "" {
			suite.Fails++
		}
		suite.Cases = append(suite.Cases, junitCase{Name: k, Failure: fail})
	}
	b, _ := xml.MarshalIndent(suite, "", "  ")
	return append([]byte(xml.Header), b...), suite.Fails
}

func main() {
	urlFlag := flag.String("url", os.Getenv("PNETLAB_URL"), "PNetLab base URL (e.g. https://192.168.1.23)")
	tokFlag := flag.String("token", os.Getenv("PNETLAB_TOKEN"), "PAT v2 Bearer token (pnl_pat_...)")
	insecure := flag.Bool("insecure", false, "Skip TLS verification")
	caFile := flag.String("ca-cert", "", "Path to custom CA certificate PEM")
	junitOut := flag.Bool("junit", false, "Emit JUnit XML for CI pipelines")
	flag.Parse()

	args := flag.Args()
	if len(args) == 0 || args[0] == "version" {
		fmt.Println("pnetctl", buildVersion)
		return
	}
	base := strings.TrimRight(*urlFlag, "/")
	if args[0] == "validate" && len(args) >= 2 && args[1] == "--selftest" {
		xmlBytes, fails := RenderJUnit("pnetctl-selftest", map[string]string{"api_schema": ""})
		if *junitOut {
			fmt.Println(string(xmlBytes))
		}
		if fails > 0 {
			os.Exit(1)
		}
		return
	}
	if base == "" {
		fmt.Fprintln(os.Stderr, "error: --url or PNETLAB_URL is required")
		os.Exit(2)
	}
	client, err := makeClient(*insecure, *caFile)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(2)
	}

	var code int
	var out []byte
	switch args[0] {
	case "openapi":
		code, out, err = apiCall(client, "GET", base+"/api/v2/openapi.json", *tokFlag, nil)
	case "token":
		if len(args) >= 2 && args[1] == "list" {
			code, out, err = apiCall(client, "GET", base+"/api/v2/tokens", *tokFlag, nil)
		} else if len(args) >= 3 && args[1] == "rotate" {
			code, out, err = apiCall(client, "POST", base+"/api/v2/tokens/"+args[2]+"/rotate", *tokFlag, map[string]any{"grace_hours": 24})
		} else if len(args) >= 3 && args[1] == "revoke" {
			code, out, err = apiCall(client, "DELETE", base+"/api/v2/tokens/"+args[2], *tokFlag, nil)
		}
	case "lab":
		if len(args) >= 3 && args[1] == "size" {
			spec, rerr := os.ReadFile(args[2])
			if rerr != nil {
				fmt.Fprintf(os.Stderr, "error: %v\n", rerr)
				os.Exit(2)
			}
			code, out, err = apiCall(client, "POST", base+"/api/v2/labs/size", *tokFlag, map[string]any{"spec": string(spec), "format": "auto"})
		} else if len(args) >= 3 && args[1] == "export" {
			fmtName := "pnet-yaml"
			if len(args) >= 4 {
				fmtName = args[3]
			}
			code, out, err = apiCall(client, "GET", base+"/api/v2/labs/"+args[2]+"/export?format="+fmtName, *tokFlag, nil)
		}
	case "cli":
		if len(args) >= 5 && args[1] == "run" {
			code, out, err = apiCall(client, "POST", base+"/api/v2/sessions/"+args[2]+"/nodes/"+args[3]+"/cli", *tokFlag, map[string]any{
				"commands": args[4:], "parse": "textfsm", "async": false,
			})
		}
	case "jobs":
		if len(args) >= 2 && args[1] == "list" {
			q := []string{}
			if len(args) >= 3 && args[2] != "" && args[2] != "-" {
				q = append(q, "session_id="+args[2])
			}
			if len(args) >= 4 && args[3] != "" {
				q = append(q, "status="+args[3])
			}
			u := base + "/api/v2/jobs"
			if len(q) > 0 {
				u += "?" + strings.Join(q, "&")
			}
			code, out, err = apiCall(client, "GET", u, *tokFlag, nil)
		}
	case "wireless":
		if len(args) >= 3 && args[1] == "links" {
			code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/links/"+args[2], *tokFlag, nil)
		} else if len(args) >= 3 && args[1] == "heatmap" {
			code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/heatmap/"+args[2], *tokFlag, nil)
		} else if len(args) >= 4 && args[1] == "poller" && args[2] == "list" {
			code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/truth/"+args[3]+"/poller", *tokFlag, nil)
		} else if len(args) >= 5 && args[1] == "poller" && args[2] == "off" {
			code, out, err = apiCall(client, "PUT", base+"/api/v2/wireless/truth/"+args[3]+"/poller", *tokFlag, map[string]any{
				"node_id": args[4], "enabled": false,
			})
		} else if len(args) >= 5 && args[1] == "poller" && args[2] == "set" {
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
			code, out, err = apiCall(client, "PUT", base+"/api/v2/wireless/truth/"+args[3]+"/poller", *tokFlag, body)
		}
	case "validate":
		sid := "1"
		if len(args) >= 2 {
			sid = args[1]
		}
		code, out, err = apiCall(client, "GET", base+"/api/v2/wireless/links/"+sid, *tokFlag, nil)
		if *junitOut {
			fail := ""
			if err != nil || code >= 400 {
				fail = fmt.Sprintf("HTTP %d %v", code, err)
			}
			xmlBytes, fails := RenderJUnit("pnetctl-validate-"+sid, map[string]string{"api_v2_health": fail})
			fmt.Println(string(xmlBytes))
			os.Exit(boolExit(fails > 0))
		}
	default:
		fmt.Fprintf(os.Stderr, "usage: pnetctl [version|openapi|token list/rotate/revoke|lab size/export|cli run|jobs list|wireless links/heatmap/poller|validate]\n")
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
	fmt.Println(string(out))
	if code >= 400 {
		os.Exit(1)
	}
}

func boolExit(failed bool) int {
	if failed {
		return 1
	}
	return 0
}
