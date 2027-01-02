package clirunner

import (
	"bytes"
	"context"
	"net"
	"strings"
	"testing"
	"time"

	"eve-pnet/internal/consolemux"
)

func TestAsyncCLIAndMultiVendorParsing(t *testing.T) {
	mgr := NewManager(nil, func(ctx context.Context, req Request, drv DriverProfile, cmd string) (string, error) {
		switch {
		case strings.Contains(cmd, "ip interface brief"):
			return "Interface              IP-Address      OK? Method Status                Protocol\nGigabitEthernet0/1     10.0.0.1        YES manual up                    up\nGigabitEthernet0/2     unassigned      YES unset  administratively down down", nil
		case strings.Contains(cmd, "ospf neighbor"):
			return "2.2.2.2         1   FULL/DR        00:00:34    10.0.0.2        GigabitEthernet0/1", nil
		case strings.Contains(cmd, "bgp summary"):
			return "10.0.0.2        4       65002      12      14       1        0        0 00:05:12        5", nil
		case cmd == "slow-check":
			time.Sleep(80 * time.Millisecond)
			return "slow-ok", nil
		default:
			return "Cisco IOS XE Software, Version 17.18.02\nR1 uptime is 2 hours", nil
		}
	})

	// Test 6+ vendor driver resolutions.
	cases := map[string]string{
		"nxosv9k":  "nxos",
		"veos":     "eos",
		"vmx":      "junos",
		"srlinux":  "srl",
		"iol":      "iol",
		"ubuntu":   "linux",
		"c8000v":   "iosxe",
		"asav":     "asa",
		"vyos":     "vyos",
		"paloalto": "panos",
	}
	for tmpl, want := range cases {
		if got := ResolveDriver("auto", tmpl).Name; got != want {
			t.Fatalf("ResolveDriver(%s) = %s, want %s", tmpl, got, want)
		}
	}

	job, err := mgr.Submit(Request{
		SessionID: "1",
		NodeID:    "1",
		Template:  "c8000v",
		Mode:      "exec",
		Parse:     "textfsm",
		Commands:  []string{"show ip interface brief", "show ip ospf neighbor", "show ip bgp summary", "show version", "slow-check"},
		Async:     true,
		TimeoutS:  300,
	})
	if err != nil {
		t.Fatalf("Submit: %v", err)
	}
	done, ok := mgr.Wait(context.Background(), job.ID)
	if !ok || done.Status != "completed" || len(done.Results) != 5 {
		t.Fatalf("unexpected job completion: ok=%v job=%+v", ok, done)
	}
	if _, isRows := done.Results[0].Parsed.([]map[string]string); !isRows {
		t.Fatalf("expected structured interface rows, got %#v", done.Results[0].Parsed)
	}
	if done.Results[4].Raw != "slow-ok" {
		t.Fatalf("expected slow-ok, got %q", done.Results[4].Raw)
	}

	// Reject control character injection.
	if err := ValidateCommands([]string{"show ver\x03reload"}, "exec"); err == nil {
		t.Fatal("expected control character injection rejection")
	}
}

func TestExecViaConsoleMuxDrainsInitialBanner(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer ln.Close()
	go func() {
		c, aerr := ln.Accept()
		if aerr != nil {
			return
		}
		defer c.Close()
		_, _ = c.Write([]byte("root@ep200:~# "))
		buf := make([]byte, 1024)
		n, rerr := c.Read(buf)
		if rerr != nil || n == 0 {
			return
		}
		_, _ = c.Write([]byte("uname -a\r\nLinux ep200 7.0.0\r\nroot@ep200:~# "))
	}()

	cm := consolemux.NewManager(nil, nil)
	defer cm.CloseAll()
	mgr := NewManager(cm, nil)
	job, err := mgr.Submit(Request{
		SessionID: "1",
		NodeID:    "1",
		Target:    ln.Addr().String(),
		Driver:    "linux",
		Commands:  []string{"uname -a"},
		TimeoutS:  5,
	})
	if err != nil {
		t.Fatalf("submit: %v", err)
	}
	done, ok := mgr.Wait(context.Background(), job.ID)
	if !ok || done.Status != "completed" || len(done.Results) != 1 {
		t.Fatalf("unexpected job: ok=%v job=%+v", ok, done)
	}
	if !strings.Contains(done.Results[0].Raw, "Linux ep200 7.0.0") {
		t.Fatalf("expected command output after banner drain, got %q", done.Results[0].Raw)
	}
}

func TestExecViaConsoleMuxAlpineANSIPrompt(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer ln.Close()
	go func() {
		c, aerr := ln.Accept()
		if aerr != nil {
			return
		}
		defer c.Close()
		_, _ = c.Write([]byte("\x1b]0;ALP-1\x07\r\nlocalhost:~# \x1b[6n"))
		buf := make([]byte, 1024)
		n, rerr := c.Read(buf)
		if rerr != nil || n == 0 {
			return
		}
		_, _ = c.Write([]byte("uname -srm\r\nLinux 6.12.0 x86_64\r\nlocalhost:~# \x1b[6n"))
	}()

	cm := consolemux.NewManager(nil, nil)
	defer cm.CloseAll()
	mgr := NewManager(cm, nil)
	job, err := mgr.Submit(Request{
		SessionID: "1",
		NodeID:    "1",
		Target:    ln.Addr().String(),
		Driver:    "linux",
		Mode:      "shell",
		Commands:  []string{"uname -srm"},
		TimeoutS:  5,
	})
	if err != nil {
		t.Fatalf("submit: %v", err)
	}
	done, ok := mgr.Wait(context.Background(), job.ID)
	if !ok || done.Status != "completed" || len(done.Results) != 1 {
		t.Fatalf("unexpected job: ok=%v job=%+v", ok, done)
	}
	if got := done.Results[0].Raw; !strings.Contains(got, "Linux 6.12.0 x86_64") {
		t.Fatalf("expected Alpine CLI output, got %q", got)
	}
}

func TestPersistentJobsSurviveRestart(t *testing.T) {
	dir := t.TempDir()
	release := make(chan struct{})
	m1 := NewPersistentManager(nil, func(ctx context.Context, req Request, drv DriverProfile, cmd string) (string, error) {
		if cmd == "block" {
			<-release
			return "late", nil
		}
		return "done:" + cmd, nil
	}, dir)

	jDone, err := m1.Submit(Request{SessionID: "1", NodeID: "1", Driver: "linux", Mode: "shell", Commands: []string{"echo ok"}, Async: true})
	if err != nil {
		t.Fatalf("Submit done: %v", err)
	}
	res, ok := m1.Wait(context.Background(), jDone.ID)
	if !ok || res.Status != "completed" {
		t.Fatalf("expected completed job, got %+v", res)
	}

	jInFlight, err := m1.Submit(Request{SessionID: "1", NodeID: "1", Driver: "linux", Mode: "shell", Commands: []string{"echo part1", "block"}, Async: true})
	if err != nil {
		t.Fatalf("Submit inflight: %v", err)
	}
	deadline := time.Now().Add(time.Second)
	for time.Now().Before(deadline) {
		cur, _ := m1.Get(jInFlight.ID)
		if cur != nil && len(cur.Results) == 1 {
			break
		}
		time.Sleep(15 * time.Millisecond)
	}

	// Simulate daemon restart by creating a fresh persistent manager rooted at dir.
	m2 := NewPersistentManager(nil, nil, dir)
	close(release)
	_, _ = m1.Wait(context.Background(), jInFlight.ID)

	gotDone, ok := m2.Get(jDone.ID)
	if !ok || gotDone.Status != "completed" || len(gotDone.Results) != 1 || gotDone.Results[0].Raw != "done:echo ok" {
		t.Fatalf("completed job did not survive restart: ok=%v job=%+v", ok, gotDone)
	}
	gotIF, ok := m2.Get(jInFlight.ID)
	if !ok || gotIF.Status != "interrupted" || len(gotIF.Results) != 1 || gotIF.Results[0].Raw != "done:echo part1" {
		t.Fatalf("in-flight job should reload as interrupted with partial results: ok=%v job=%+v", ok, gotIF)
	}
	if listed := m2.List("1", "", 10); len(listed) != 2 {
		t.Fatalf("expected 2 listed jobs, got %d", len(listed))
	}
	if intr := m2.List("1", "interrupted", 10); len(intr) != 1 || intr[0].ID != jInFlight.ID {
		t.Fatalf("expected 1 interrupted job, got %+v", intr)
	}
}

func TestParseOutputNXOSVersionSkipsProse(t *testing.T) {
	raw := "Cisco Nexus Operating System (NX-OS) Software\nThis software is version of Cisco.\n  NXOS: version 10.6(2)F\nKernel uptime is 0 day(s), 0 hour(s), 4 minute(s), 34 second(s)\n"
	parsed, ok := ParseOutput("nxos", "show version", raw).(map[string]string)
	if !ok || parsed["version"] != "10.6(2)F" {
		t.Fatalf("expected NX-OS version 10.6(2)F, got %#v", parsed)
	}
}

func TestParseOutputJunosVersion(t *testing.T) {
	raw := "Model: vSRX\nJunos: 24.2R1.17\nJUNOS OS Kernel 64-bit XEN [20240618.78e5114_builder_bsd15_242]\n"
	parsed, ok := ParseOutput("junos", "show version", raw).(map[string]string)
	if !ok || parsed["version"] != "24.2R1.17" {
		t.Fatalf("expected Junos version 24.2R1.17, got %#v", parsed)
	}
}

func TestConfigModeBatchEnterDoPrefixAndMultiLineExit(t *testing.T) {
	cases := []struct {
		name      string
		driver    string
		cmds      []string
		wantSeq   []string
		promptOut string
	}{
		{
			name:      "ios",
			driver:    "ios",
			cmds:      []string{"hostname R1", "show version"},
			wantSeq:   []string{"configure terminal", "hostname R1", "do show version", "end"},
			promptOut: "R1(config)# ",
		},
		{
			name:      "iosxr_multiline_exit",
			driver:    "iosxr",
			cmds:      []string{"hostname XR1"},
			wantSeq:   []string{"configure terminal", "hostname XR1", "commit", "end"},
			promptOut: "RP/0/RP0/CPU0:XR1(config)# ",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			ln, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatalf("listen: %v", err)
			}
			defer ln.Close()
			gotCh := make(chan []string, 1)
			go func() {
				c, aerr := ln.Accept()
				if aerr != nil {
					return
				}
				defer c.Close()
				_, _ = c.Write([]byte("R1# "))
				buf := make([]byte, 2048)
				var seen []string
				var rem string
				for {
					n, rerr := c.Read(buf)
					if n > 0 {
						rem += string(buf[:n])
						for {
							idx := strings.IndexAny(rem, "\r\n")
							if idx < 0 {
								break
							}
							line := strings.TrimSpace(rem[:idx])
							rem = rem[idx+1:]
							if line == "" {
								continue
							}
							if strings.HasPrefix(line, "terminal ") {
								_, _ = c.Write([]byte(line + "\r\nR1# "))
								continue
							}
							seen = append(seen, line)
							_, _ = c.Write([]byte(line + "\r\nok\r\n" + tc.promptOut))
						}
					}
					if rerr != nil {
						gotCh <- seen
						return
					}
				}
			}()

			cm := consolemux.NewManager(nil, nil)
			defer cm.CloseAll()
			mgr := NewManager(cm, nil)
			job, err := mgr.Submit(Request{
				SessionID: "1",
				NodeID:    "1",
				Target:    ln.Addr().String(),
				Driver:    tc.driver,
				Mode:      "config",
				Commands:  tc.cmds,
				TimeoutS:  5,
			})
			if err != nil {
				t.Fatalf("submit: %v", err)
			}
			done, ok := mgr.Wait(context.Background(), job.ID)
			cm.CloseAll()
			if !ok || done.Status != "completed" || len(done.Results) != len(tc.cmds) {
				t.Fatalf("unexpected job result: ok=%v job=%+v", ok, done)
			}
			select {
			case got := <-gotCh:
				if strings.Join(got, "|") != strings.Join(tc.wantSeq, "|") {
					t.Fatalf("got command sequence %v, want %v", got, tc.wantSeq)
				}
			case <-time.After(2 * time.Second):
				t.Fatal("timed out waiting for fake console transcript")
			}
		})
	}
}

func TestExecViaConsoleMuxStripsAndRefusesTelnetIAC(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer ln.Close()

	var sawRefusal []byte
	refusalCh := make(chan []byte, 1)
	go func() {
		c, aerr := ln.Accept()
		if aerr != nil {
			return
		}
		defer c.Close()
		// Send Telnet IAC WILL ECHO + IAC DO NAWS + banner prompt.
		_, _ = c.Write(append([]byte{0xff, 251, 1, 0xff, 253, 31}, []byte("R1# ")...))
		buf := make([]byte, 2048)
		var all []byte
		for {
			_ = c.SetReadDeadline(time.Now().Add(2 * time.Second))
			n, rerr := c.Read(buf)
			if n > 0 {
				all = append(all, buf[:n]...)
				if bytes.Contains(all, []byte("show version\r")) {
					_, _ = c.Write([]byte{0xff, 251, 3})
					_, _ = c.Write([]byte("show version\r\nCisco IOS\r\nR1# "))
					break
				}
			}
			if rerr != nil {
				break
			}
		}
		refusalCh <- all
	}()

	cm := consolemux.NewManager(nil, nil)
	defer cm.CloseAll()
	mgr := NewManager(cm, nil)
	job, err := mgr.Submit(Request{
		SessionID: "1",
		NodeID:    "1",
		Target:    ln.Addr().String(),
		Driver:    "ios",
		Commands:  []string{"show version"},
		TimeoutS:  5,
	})
	if err != nil {
		t.Fatalf("submit: %v", err)
	}
	done, ok := mgr.Wait(context.Background(), job.ID)
	if !ok || done.Status != "completed" || len(done.Results) != 1 {
		t.Fatalf("unexpected job: ok=%v job=%+v", ok, done)
	}
	if strings.Contains(done.Results[0].Raw, "\xff") || !strings.Contains(done.Results[0].Raw, "Cisco IOS") {
		t.Fatalf("expected clean output without IAC bytes, got %q", done.Results[0].Raw)
	}
	select {
	case sawRefusal = <-refusalCh:
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for IAC refusal bytes")
	}
	wantDontEcho := []byte{0xff, 254, 1}
	wantWontNaws := []byte{0xff, 252, 31}
	if !bytes.Contains(sawRefusal, wantDontEcho) || !bytes.Contains(sawRefusal, wantWontNaws) {
		t.Fatalf("expected DONT ECHO and WONT NAWS replies, got %x", sawRefusal)
	}
}

func TestIACFilterSplitAcrossChunks(t *testing.T) {
	var f iacFilter
	// Split 3-byte WILL ECHO (0xff 0xfb 0x01) + SB..SE (0xff 0xfa 0x18 0x00 0xff 0xf0) + DO NAWS (0xff 0xfd 0x1f) across chunks.
	chunks := [][]byte{
		{'O', 'K', 0xff},
		{251},
		{1, '!', 0xff, 250, 24},
		{0, 0xff},
		{240, 0xff, 253},
		{31, 'X'},
	}
	var cleanAll, repAll []byte
	for _, ch := range chunks {
		cl, rep := f.Process(ch)
		cleanAll = append(cleanAll, cl...)
		repAll = append(repAll, rep...)
	}
	if string(cleanAll) != "OK!X" {
		t.Fatalf("expected clean output %q, got %q (%x)", "OK!X", string(cleanAll), cleanAll)
	}
	wantRep := []byte{0xff, 254, 1, 0xff, 252, 31}
	if !bytes.Equal(repAll, wantRep) {
		t.Fatalf("expected IAC refusal %x, got %x", wantRep, repAll)
	}
}

func TestEnableEscalationInExecAndConfigModes(t *testing.T) {
	for _, mode := range []string{"exec", "config"} {
		t.Run(mode, func(t *testing.T) {
			ln, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatalf("listen: %v", err)
			}
			defer ln.Close()
			seenCh := make(chan []string, 1)
			go func() {
				c, aerr := ln.Accept()
				if aerr != nil {
					return
				}
				defer c.Close()
				priv := false
				inConf := false
				prompt := func() string {
					if inConf {
						return "R1(config)# "
					}
					if priv {
						return "R1# "
					}
					return "R1> "
				}
				_, _ = c.Write([]byte(prompt()))
				buf := make([]byte, 1024)
				var rem string
				var seen []string
				for {
					n, rerr := c.Read(buf)
					if n > 0 {
						rem += string(buf[:n])
						for {
							idx := strings.IndexAny(rem, "\r\n")
							if idx < 0 {
								break
							}
							line := strings.TrimSpace(rem[:idx])
							rem = rem[idx+1:]
							if line == "" {
								_, _ = c.Write([]byte("\r\n" + prompt()))
								continue
							}
							seen = append(seen, line)
							switch {
							case line == "enable":
								priv = true
								_, _ = c.Write([]byte("enable\r\n" + prompt()))
							case line == "configure terminal":
								if priv {
									inConf = true
									_, _ = c.Write([]byte("configure terminal\r\n" + prompt()))
								} else {
									_, _ = c.Write([]byte("configure terminal\r\n% Invalid input\r\n" + prompt()))
								}
							case line == "end":
								inConf = false
								_, _ = c.Write([]byte("end\r\n" + prompt()))
							case line == "show privilege":
								_, _ = c.Write([]byte("show privilege\r\nCurrent privilege level is 15\r\n" + prompt()))
							default:
								_, _ = c.Write([]byte(line + "\r\nok\r\n" + prompt()))
							}
						}
					}
					if rerr != nil {
						seenCh <- seen
						return
					}
				}
			}()

			cm := consolemux.NewManager(nil, nil)
			defer cm.CloseAll()
			mgr := NewManager(cm, nil)
			cmds := []string{"show privilege"}
			if mode == "config" {
				cmds = []string{"interface Loopback97"}
			}
			job, err := mgr.Submit(Request{
				SessionID: "1",
				NodeID:    "1",
				Target:    ln.Addr().String(),
				Driver:    "ios",
				Mode:      mode,
				Commands:  cmds,
				TimeoutS:  5,
			})
			if err != nil {
				t.Fatalf("submit: %v", err)
			}
			done, ok := mgr.Wait(context.Background(), job.ID)
			cm.CloseAll()
			if !ok || done.Status != "completed" || len(done.Results) != 1 || done.Results[0].Error != "" {
				t.Fatalf("unexpected job result: ok=%v job=%+v", ok, done)
			}
			if mode == "exec" && !strings.Contains(done.Results[0].Raw, "level is 15") {
				t.Fatalf("expected privilege level 15 after enable escalation, got %q", done.Results[0].Raw)
			}
			select {
			case seen := <-seenCh:
				foundEnable := false
				for _, s := range seen {
					if s == "enable" {
						foundEnable = true
						break
					}
				}
				if !foundEnable {
					t.Fatalf("expected enable command sent, saw %v", seen)
				}
			case <-time.After(2 * time.Second):
				t.Fatal("timed out waiting for fake console transcript")
			}
		})
	}
}
