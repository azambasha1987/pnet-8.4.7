//go:build linux

package main

import (
	"context"
	"fmt"
	"net"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const (
	recSoAttachFilter  = 26
	recSoTimestampNS   = 35 // Linux x86_64 SOL_SOCKET SO_TIMESTAMPNS
	recScmTimestampNS  = 35
	recSolPacket       = 263
	recPacketAuxdata   = 8
	recPacketOutgoing  = 4
	recTpVlanValid     = 0x10
	recEthPAll         = 0x0003
	recSnaplen         = 400
	recAncBufLen       = 128
	recMaxBPFInsns     = 512
)

type recSockFilter struct {
	Code uint16
	Jt   uint8
	Jf   uint8
	K    uint32
}

type recSockFprog struct {
	Len    uint16
	Pad    [6]byte
	Filter *recSockFilter
}

var (
	recSafeIfaceRe = regexp.MustCompile(`^(vunl[0-9]+_[0-9]+|veth[A-Za-z0-9_-]+|vnet[0-9]+_[0-9]+)$`)
)

func recHtons(v uint16) uint16 { return (v << 8) | (v >> 8) }

func compileTcpdumpBPF(expr string) ([]recSockFilter, error) {
	expr = strings.TrimSpace(expr)
	if expr == "" || len(expr) > 1024 {
		return nil, fmt.Errorf("invalid filter expression")
	}
	if strings.ContainsAny(expr, ";|&`$\\\n\r\x00") {
		return nil, fmt.Errorf("disallowed characters in filter expression")
	}
	for _, tok := range strings.Fields(expr) {
		if strings.HasPrefix(tok, "-") {
			return nil, fmt.Errorf("filter expression cannot contain CLI flags (%q)", tok)
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	// Compile explicitly for Ethernet (DLT_EN10MB, 14-byte header) matching AF_PACKET TAP sockets.
	// Never use "-i any" (SLL2 20-byte header on libpcap 1.10.6 / SLL 16-byte on older builds).
	// On Ubuntu 26.04 (tcpdump 4.99.6), "-r /dev/null" fails with "truncated dump file", so run
	// "-y EN10MB" directly first, falling back to a minimal 24-byte EN10MB pcap header if needed.
	out, err := exec.CommandContext(ctx, "tcpdump", "-ddd", "-y", "EN10MB", "--", expr).Output()
	if err != nil {
		if tf, terr := os.CreateTemp("", "pnet-en10mb-*.pcap"); terr == nil {
			tfName := tf.Name()
			defer os.Remove(tfName)
			// PCAP global header: magic LE, v2.4, tz=0, sigfigs=0, snaplen=65535, linktype=1 (EN10MB)
			hdr := []byte{
				0xd4, 0xc3, 0xb2, 0xa1,
				0x02, 0x00, 0x04, 0x00,
				0x00, 0x00, 0x00, 0x00,
				0x00, 0x00, 0x00, 0x00,
				0xff, 0xff, 0x00, 0x00,
				0x01, 0x00, 0x00, 0x00,
			}
			_, werr := tf.Write(hdr)
			_ = tf.Close()
			if werr == nil {
				out, err = exec.CommandContext(ctx, "tcpdump", "-ddd", "-r", tfName, "--", expr).Output()
			}
		}
		if err != nil {
			return nil, fmt.Errorf("bpf compile failed for EN10MB: %w", err)
		}
	}
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	if len(lines) < 2 {
		return nil, fmt.Errorf("empty bpf output")
	}
	n, err := strconv.Atoi(strings.TrimSpace(lines[0]))
	if err != nil || n <= 0 || n > recMaxBPFInsns || len(lines) < n+1 {
		return nil, fmt.Errorf("bad bpf instruction count")
	}
	insns := make([]recSockFilter, 0, n)
	for i := 1; i <= n; i++ {
		f := strings.Fields(lines[i])
		if len(f) != 4 {
			return nil, fmt.Errorf("malformed bpf line")
		}
		code, err1 := strconv.ParseUint(f[0], 10, 16)
		jt, err2 := strconv.ParseUint(f[1], 10, 8)
		jf, err3 := strconv.ParseUint(f[2], 10, 8)
		k, err4 := strconv.ParseUint(f[3], 10, 32)
		if err1 != nil || err2 != nil || err3 != nil || err4 != nil {
			return nil, fmt.Errorf("bad bpf field")
		}
		insns = append(insns, recSockFilter{Code: uint16(code), Jt: uint8(jt), Jf: uint8(jf), K: uint32(k)})
	}
	return insns, nil
}

func openRecPacketSocket(iface string, bpf []recSockFilter) (int, error) {
	if !recSafeIfaceRe.MatchString(iface) {
		return -1, fmt.Errorf("refusing unsafe interface name %q", iface)
	}
	ifc, err := net.InterfaceByName(iface)
	if err != nil {
		return -1, err
	}
	// Bind with protocol=0 first so zero cross-interface frames leak before filter attachment.
	fd, err := syscall.Socket(syscall.AF_PACKET, syscall.SOCK_RAW, 0)
	if err != nil {
		return -1, err
	}
	if len(bpf) > 0 {
		prog := recSockFprog{Len: uint16(len(bpf)), Filter: &bpf[0]}
		_, _, errno := syscall.Syscall6(
			syscall.SYS_SETSOCKOPT, uintptr(fd), uintptr(syscall.SOL_SOCKET),
			uintptr(recSoAttachFilter), uintptr(unsafe.Pointer(&prog)), uintptr(unsafe.Sizeof(prog)), 0,
		)
		if errno != 0 {
			_ = syscall.Close(fd)
			return -1, errno
		}
	}
	_ = syscall.SetsockoptInt(fd, recSolPacket, recPacketAuxdata, 1)
	_ = syscall.SetsockoptInt(fd, syscall.SOL_SOCKET, recSoTimestampNS, 1)
	_ = syscall.SetsockoptInt(fd, syscall.SOL_SOCKET, syscall.SO_RCVBUF, 262144)
	tv := syscall.Timeval{Sec: 0, Usec: 200000} // 200ms wakeup so Stop closes cleanly
	_ = syscall.SetsockoptTimeval(fd, syscall.SOL_SOCKET, syscall.SO_RCVTIMEO, &tv)

	sll := syscall.SockaddrLinklayer{
		Protocol: recHtons(recEthPAll),
		Ifindex:  ifc.Index,
	}
	if err := syscall.Bind(fd, &sll); err != nil {
		_ = syscall.Close(fd)
		return -1, err
	}
	return fd, nil
}

func parseAncillaryMeta(oob []byte) (vlan int, tsNs int64) {
	cmsgs, err := syscall.ParseSocketControlMessage(oob)
	if err != nil {
		return 0, 0
	}
	for _, cm := range cmsgs {
		if cm.Header.Level == recSolPacket && cm.Header.Type == recPacketAuxdata && len(cm.Data) >= 18 {
			status := *(*uint32)(unsafe.Pointer(&cm.Data[0]))
			if status&recTpVlanValid != 0 {
				tci := *(*uint16)(unsafe.Pointer(&cm.Data[16]))
				vlan = int(tci & 0x0FFF)
			}
		} else if cm.Header.Level == syscall.SOL_SOCKET && cm.Header.Type == recScmTimestampNS && len(cm.Data) >= 16 {
			sec := *(*int64)(unsafe.Pointer(&cm.Data[0]))
			nsec := *(*int64)(unsafe.Pointer(&cm.Data[8]))
			tsNs = sec*1_000_000_000 + nsec
		}
	}
	return vlan, tsNs
}

func runTapCaptureLoop(ctx context.Context, sess *watchRecSession, iface string, lk watchLinkMeta, bpf []recSockFilter) {
	fd, err := openRecPacketSocket(iface, bpf)
	if err != nil {
		// Fail closed instead of silently dropping the user's BPF filter and recording unfiltered traffic.
		sess.mu.Lock()
		sess.lastError = fmt.Sprintf("capture socket/filter failed on %s: %v", iface, err)
		sess.mu.Unlock()
		return
	}
	defer syscall.Close(fd)

	pktBuf := make([]byte, recSnaplen)
	oobBuf := make([]byte, recAncBufLen)
	for {
		select {
		case <-ctx.Done():
			return
		default:
		}
		n, oobn, _, from, err := syscall.Recvmsg(fd, pktBuf, oobBuf, syscall.MSG_TRUNC)
		if err != nil {
			if err == syscall.EAGAIN || err == syscall.EWOULDBLOCK || err == syscall.EINTR {
				continue
			}
			if err == syscall.ENODEV || err == syscall.ENXIO {
				return
			}
			continue
		}
		if n <= 0 {
			continue
		}
		wirelen := n
		copied := n
		if copied > len(pktBuf) {
			copied = len(pktBuf)
		}
		isOut := true
		if sll, ok := from.(*syscall.SockaddrLinklayer); ok {
			isOut = sll.Pkttype != recPacketOutgoing
		}
		if lk.Flip {
			isOut = !isOut
		}
		dir := "in"
		if isOut {
			dir = "out"
		}
		vlan, tsNs := parseAncillaryMeta(oobBuf[:oobn])
		if tsNs == 0 {
			tsNs = time.Now().UnixNano()
		}
		pktCopy := make([]byte, copied)
		copy(pktCopy, pktBuf[:copied])
		sess.appendWireFrame(iface, lk, dir, pktCopy, wirelen, vlan, tsNs)
	}
}
