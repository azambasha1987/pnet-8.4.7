package labspec

import (
	"strings"
	"testing"
)

func TestRoundTripAndKSMSizer(t *testing.T) {
	lab := Lab{
		ID:          "11111111-2222-3333-4444-555555555555",
		Name:        "BGP Core",
		Version:     "1",
		Description: "Dual-core demo",
		Nodes: []Node{
			{ID: "1", Name: "NX1", Template: "nxosv9k", CPU: 2, RAMMB: 6144, Priority: 10, Tags: []string{"core"}, Config: "hostname NX1", UseInTestbed: true},
			{ID: "2", Name: "NX2", Template: "nxosv9k", CPU: 2, RAMMB: 6144, Priority: 10, Tags: []string{"core"}, Config: "hostname NX2", UseInTestbed: true},
			{ID: "3", Name: "R1", Template: "iol", CPU: 1, RAMMB: 512, Priority: 5, Tags: []string{"edge"}, UseInTestbed: true},
		},
		Links: []Link{{ID: "l1", Src: "1", SrcIf: "Eth1/1", Dst: "2", DstIf: "Eth1/1"}},
	}

	// pnet-yaml round trip
	py, err := Export(lab, "pnet-yaml")
	if err != nil {
		t.Fatalf("export pnet-yaml: %v", err)
	}
	gotP, err := Import(py, "auto")
	if err != nil || len(gotP.Nodes) != 3 || len(gotP.Links) != 1 || gotP.Nodes[0].Config != "hostname NX1" {
		t.Fatalf("pnet-yaml round trip failed: err=%v lab=%+v", err, gotP)
	}

	// cml-yaml round trip
	cy, err := Export(lab, "cml-yaml")
	if err != nil {
		t.Fatalf("export cml-yaml: %v", err)
	}
	gotC, err := Import(cy, "auto")
	if err != nil || len(gotC.Nodes) != 3 || gotC.Nodes[0].Template != "nxosv9k" || gotC.Nodes[0].Priority != 10 {
		t.Fatalf("cml-yaml round trip failed: err=%v lab=%+v", err, gotC)
	}

	// clab-yaml round trip
	cl, err := Export(lab, "clab-yaml")
	if err != nil {
		t.Fatalf("export clab-yaml: %v", err)
	}
	gotCL, err := Import(cl, "auto")
	if err != nil || len(gotCL.Nodes) != 3 || len(gotCL.Links) != 1 {
		t.Fatalf("clab-yaml round trip failed: err=%v lab=%+v", err, gotCL)
	}

	// unl XML round trip (nodes + links)
	ux, err := Export(lab, "unl")
	if err != nil {
		t.Fatalf("export unl: %v", err)
	}
	gotU, err := Import(ux, "auto")
	if err != nil || len(gotU.Nodes) != 3 || len(gotU.Links) != 1 || gotU.ID != lab.ID {
		t.Fatalf("unl round trip failed: err=%v lab=%+v xml=%s", err, gotU, ux)
	}

	// Solo nxosv9k must reflect live single-copy RSS (~5,222 MiB, within +/-15% of measured 5,466 MiB).
	solo := SizeLab(Lab{Nodes: []Node{{ID: "1", Name: "NX1", Template: "nxosv9k", CPU: 2, RAMMB: 6144}}}, nil)
	if solo.EstimatedRSSMB < 5000 || solo.EstimatedRSSMB > 5700 {
		t.Fatalf("expected solo nxosv9k RSS near 5222 MiB, got %+v", solo)
	}

	// KSM sizing must be materially below nominal sum on twin nxosv9k nodes.
	rep := SizeLab(lab, []HostCapacity{{HostID: 0, Name: "Master", FreeRAM: 16384}, {HostID: 1, Name: "Sat1", FreeRAM: 16384}})
	if rep.EstimatedRSSMB >= rep.NominalRAMMB || rep.SavedRAMMB <= 5000 {
		t.Fatalf("expected significant KSM savings, got %+v", rep)
	}

	tb, err := GenerateTestbed(lab, "pyats", map[string]string{"1": "10.0.0.1"})
	if err != nil || !strings.Contains(tb, "10.0.0.1") {
		t.Fatalf("testbed failed: %v %q", err, tb)
	}
	tbJSON, err := GenerateTestbed(lab, "json", map[string]string{"1": "10.0.0.1"})
	if err != nil || !strings.Contains(tbJSON, `"mgmt_ip": "10.0.0.1"`) || !strings.Contains(tbJSON, `"devices": [`) {
		t.Fatalf("json testbed failed: %v %q", err, tbJSON)
	}
}
