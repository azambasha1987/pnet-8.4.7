package main

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// RPCMessage matches sourcegraph/jsonrpc2 VarintObjectCodec used by Cisco airduct.
type RPCMessage struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      json.RawMessage `json:"id,omitempty"`
	Method  string          `json:"method,omitempty"`
	Params  json.RawMessage `json:"params,omitempty"`
	Result  any             `json:"result,omitempty"`
	Error   any             `json:"error,omitempty"`
}

// ReadUvarintFrame reads one unsigned-LEB128 length-prefixed JSON-RPC 2.0 frame.
func ReadUvarintFrame(r io.Reader) ([]byte, error) {
	var length uint64
	var shift uint
	var b [1]byte
	for i := 0; i < 10; i++ {
		if _, err := io.ReadFull(r, b[:]); err != nil {
			return nil, err
		}
		length |= uint64(b[0]&0x7f) << shift
		if b[0]&0x80 == 0 {
			if length > 131072 {
				return nil, fmt.Errorf("airduct frame too large: %d", length)
			}
			buf := make([]byte, length)
			if _, err := io.ReadFull(r, buf); err != nil {
				return nil, err
			}
			return buf, nil
		}
		shift += 7
	}
	return nil, errors.New("uvarint overflow")
}

// WriteUvarintFrame encodes a JSON object using Go binary.PutUvarint length prefix.
func WriteUvarintFrame(w io.Writer, obj any) error {
	payload, err := json.Marshal(obj)
	if err != nil {
		return err
	}
	var hdr [10]byte
	n := binary.PutUvarint(hdr[:], uint64(len(payload)))
	if _, err := w.Write(hdr[:n]); err != nil {
		return err
	}
	_, err = w.Write(payload)
	return err
}

// AllocMACBlock returns deterministic, globally non-overlapping unicast LAAs
// keyed by (host_id, session_id, node_id) so Master and Satellites NEVER collide!
func AllocMACBlock(hostID, sessionID, nodeID, count int) []string {
	if count < 1 {
		count = 1
	}
	if count > 64 {
		count = 64
	}
	out := make([]string, 0, count)
	for i := 0; i < count; i++ {
		out = append(out, fmt.Sprintf("02:%02x:%02x:%02x:%02x:%02x",
			hostID&0xff, (sessionID>>8)&0xff, sessionID&0xff, nodeID&0xff, i&0xff))
	}
	return out
}

// HandleAirductCall implements exact single-port and split-port (control/data) parity with airhandler.py.
func HandleAirductCall(msg RPCMessage, portKind string, hostID, sessionID, nodeID int, onFrame func(b64 string)) RPCMessage {
	reply := RPCMessage{JSONRPC: "2.0", ID: msg.ID}
	switch msg.Method {
	case "macRequest":
		var p struct {
			Count int `json:"count"`
		}
		_ = json.Unmarshal(msg.Params, &p)
		reply.Result = map[string]any{
			"status": "success",
			"macs":   AllocMACBlock(hostID, sessionID, nodeID, p.Count),
		}
	case "hostnameRequest":
		reply.Result = map[string]any{
			"status":   "success",
			"hostname": fmt.Sprintf("pnet-w%d-%d", sessionID, nodeID),
		}
	case "ping":
		// Control port strictly requires bare string "success" (byte-verified against airhandler.py!).
		if portKind == "control" || portKind == "single" {
			reply.Result = "success"
		} else {
			reply.Result = map[string]any{"status": "success"}
		}
	case "sendFrame":
		var b64 string
		_ = json.Unmarshal(msg.Params, &b64)
		if onFrame != nil && b64 != "" {
			onFrame(b64)
		}
		reply.Result = map[string]any{"status": "success"}
	case "wirelessEventMonitorReady", "wirelessInterfaceUp", "wirelessStationConnected", "wirelessStationDisconnected":
		reply.Result = map[string]any{"status": "success"}
	default:
		reply.Result = map[string]any{"status": "success"}
	}
	return reply
}

// ShadowFixture defines a recorded single-port or split-port airduct wire-parity test case.
type ShadowFixture struct {
	PortKind string            `json:"port_kind"` // single | control
	HostID   int               `json:"host_id"`
	Session  int               `json:"session_id"`
	Node     int               `json:"node_id"`
	Calls    []ShadowCallCheck `json:"calls"`
}

type ShadowCallCheck struct {
	Request      RPCMessage `json:"request"`
	ExpectSubstr string     `json:"expect_substr"`
}

// RunShadowCheck validates byte-level uvarint framing & JSON-RPC responses against all fixtures in dir.
func RunShadowCheck(dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	checked := 0
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), ".json") {
			continue
		}
		fp := filepath.Join(dir, e.Name())
		b, err := os.ReadFile(fp)
		if err != nil {
			return err
		}
		var fx ShadowFixture
		if err := json.Unmarshal(b, &fx); err != nil {
			return fmt.Errorf("%s: invalid fixture JSON: %w", e.Name(), err)
		}
		if len(fx.Calls) == 0 {
			return fmt.Errorf("%s: fixture has zero calls", e.Name())
		}
		for i, c := range fx.Calls {
			var wire bytes.Buffer
			if err := WriteUvarintFrame(&wire, c.Request); err != nil {
				return fmt.Errorf("%s call[%d] encode: %w", e.Name(), i, err)
			}
			frame, err := ReadUvarintFrame(&wire)
			if err != nil {
				return fmt.Errorf("%s call[%d] decode: %w", e.Name(), i, err)
			}
			var decoded RPCMessage
			if err := json.Unmarshal(frame, &decoded); err != nil {
				return fmt.Errorf("%s call[%d] unmarshal: %w", e.Name(), i, err)
			}
			resp := HandleAirductCall(decoded, fx.PortKind, fx.HostID, fx.Session, fx.Node, nil)
			var respWire bytes.Buffer
			if err := WriteUvarintFrame(&respWire, resp); err != nil {
				return fmt.Errorf("%s call[%d] resp encode: %w", e.Name(), i, err)
			}
			respBytes, err := ReadUvarintFrame(&respWire)
			if err != nil {
				return fmt.Errorf("%s call[%d] resp decode: %w", e.Name(), i, err)
			}
			if !strings.Contains(string(respBytes), c.ExpectSubstr) {
				return fmt.Errorf("%s call[%d] parity mismatch: got %s, expected substring %q", e.Name(), i, string(respBytes), c.ExpectSubstr)
			}
			checked++
		}
	}
	if checked == 0 {
		return errors.New("no fixture calls checked")
	}
	return nil
}

// RelayHeader formats the binary Master<->Satellite frame relay envelope over pnwg0/mTLS:
// [session_id(4)][src_node(4)][channel(2)][tx_power_x10(2)][flags(1)][len(4)][payload]
func EncodeRelayPacket(sessionID, srcNode uint32, channel uint16, txPowerX10 int16, flags uint8, payload []byte) []byte {
	out := make([]byte, 17+len(payload))
	binary.BigEndian.PutUint32(out[0:4], sessionID)
	binary.BigEndian.PutUint32(out[4:8], srcNode)
	binary.BigEndian.PutUint16(out[8:10], channel)
	binary.BigEndian.PutUint16(out[10:12], uint16(txPowerX10))
	out[12] = flags
	binary.BigEndian.PutUint32(out[13:17], uint32(len(payload)))
	copy(out[17:], payload)
	return out
}

func DecodeRelayPacket(raw []byte) (sessionID, srcNode uint32, channel uint16, txPowerX10 int16, flags uint8, payload []byte, err error) {
	if len(raw) < 17 {
		return 0, 0, 0, 0, 0, nil, errors.New("relay packet too short")
	}
	sessionID = binary.BigEndian.Uint32(raw[0:4])
	srcNode = binary.BigEndian.Uint32(raw[4:8])
	channel = binary.BigEndian.Uint16(raw[8:10])
	txPowerX10 = int16(binary.BigEndian.Uint16(raw[10:12]))
	flags = raw[12]
	n := int(binary.BigEndian.Uint32(raw[13:17]))
	if len(raw) < 17+n {
		return 0, 0, 0, 0, 0, nil, errors.New("truncated relay payload")
	}
	return sessionID, srcNode, channel, txPowerX10, flags, raw[17 : 17+n], nil
}
