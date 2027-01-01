//go:build !linux

package main

import (
	"context"
	"fmt"
)

type recSockFilter struct {
	Code uint16
	Jt   uint8
	Jf   uint8
	K    uint32
}

func compileTcpdumpBPF(expr string) ([]recSockFilter, error) {
	return nil, fmt.Errorf("AF_PACKET recording requires Linux")
}

func runTapCaptureLoop(ctx context.Context, sess *watchRecSession, iface string, lk watchLinkMeta, bpf []recSockFilter) {
	<-ctx.Done()
}
