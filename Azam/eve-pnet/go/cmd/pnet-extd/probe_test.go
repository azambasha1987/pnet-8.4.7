package main

import "testing"

func TestBuildProbeCommand(t *testing.T) {
	// VPCS ICMP
	c, err := buildProbeCommand("vpcs", probeRequest{Dst: "10.10.2.10", Proto: "icmp", Count: 3, Size: 64})
	if err != nil || c != "ping 10.10.2.10 -c 3 -l 64" {
		t.Fatalf("vpcs icmp = (%q,%v)", c, err)
	}
	// VPCS TCP
	c, err = buildProbeCommand("vpcs", probeRequest{Dst: "10.10.2.10", Proto: "tcp", Port: 80, Count: 1})
	if err != nil || c != "ping 10.10.2.10 -P 6 -p 80 -c 1" {
		t.Fatalf("vpcs tcp = (%q,%v)", c, err)
	}
	// IOS ICMP with DF & size
	c, err = buildProbeCommand("ios", probeRequest{Dst: "10.10.2.10", Proto: "icmp", Count: 2, Size: 100, DF: true})
	if err != nil || c != "ping 10.10.2.10 repeat 2 timeout 2 size 100 df-bit" {
		t.Fatalf("ios icmp = (%q,%v)", c, err)
	}
	// IOS rejects HTTP honestly
	if _, err = buildProbeCommand("ios", probeRequest{Dst: "10.10.2.10", Proto: "http"}); err == nil {
		t.Fatalf("expected ios http to be rejected")
	}
	// Shell injection rejected
	if _, err = buildProbeCommand("linux", probeRequest{Dst: "10.10.2.10; id", Proto: "icmp"}); err == nil {
		t.Fatalf("expected shell injection to be rejected")
	}
	// Linux IPv6 HTTP bracketed
	c, err = buildProbeCommand("linux", probeRequest{Dst: "2001:db8::1", Proto: "http", Port: 8080})
	if err != nil || c != "curl -sS -m 3 -o /dev/null -w 'HTTP %{http_code}\\n' http://[2001:db8::1]:8080/ 2>&1" {
		t.Fatalf("linux ipv6 http = (%q,%v)", c, err)
	}
	// DNS server injection rejected
	if _, err = buildProbeCommand("linux", probeRequest{Dst: "example.com", Proto: "dns", DNSServer: "8.8.8.8;rm"}); err == nil {
		t.Fatalf("expected invalid dns_server to be rejected")
	}
}

func TestProbeSucceeded(t *testing.T) {
	if !probeSucceeded("icmp", "64 bytes from 10.10.2.10 icmp_seq=1 time=2.1 ms") {
		t.Fatalf("expected vpcs icmp success")
	}
	if probeSucceeded("icmp", "host (10.10.2.10) not reachable") {
		t.Fatalf("expected vpcs unreachable failure")
	}
	if !probeSucceeded("http", "HTTP 200") {
		t.Fatalf("expected http 200 success")
	}
	iosOk := "Sending 2, 100-byte ICMP Echos to 10.10.2.10, timeout is 2 seconds:\n!!\nSuccess rate is 100 percent (2/2), round-trip min/avg/max = 1/1/1 ms"
	if !probeSucceeded("icmp", iosOk) {
		t.Fatalf("expected IOS ping 100%% success despite 'timeout is' header")
	}
	iosFail := "Sending 2, 100-byte ICMP Echos to 10.10.2.99, timeout is 2 seconds:\n..\nSuccess rate is 0 percent (0/2)"
	if probeSucceeded("icmp", iosFail) {
		t.Fatalf("expected IOS ping 0%% failure")
	}
}
