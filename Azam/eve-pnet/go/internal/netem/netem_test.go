package netem

import "testing"

func TestNonDestructiveToggle(t *testing.T) {
	s := NewStore(t.TempDir())
	if err := s.Set("1", "2", Condition{Enabled: true, DelayMs: 45, JitterMs: 5, LossPct: 1.5, RateKbps: 10000}); err != nil {
		t.Fatalf("Set: %v", err)
	}
	off, err := s.Toggle("1", "2", false)
	if err != nil || off.Enabled || off.DelayMs != 45 || off.LossPct != 1.5 {
		t.Fatalf("toggle off lost values: %+v err=%v", off, err)
	}
	on, _ := s.Toggle("1", "2", true)
	if !on.Enabled || on.DelayMs != 45 || on.RateKbps != 10000 {
		t.Fatalf("toggle on wrong: %+v", on)
	}
}

func TestBuildTCArgsAndIfaceValidation(t *testing.T) {
	if err := ValidateIface("eth0;rm -rf /"); err == nil {
		t.Fatal("expected shell injection interface rejected")
	}
	if err := ValidateIface("vunl19_1"); err != nil {
		t.Fatalf("valid iface rejected: %v", err)
	}
	onArgs := BuildTCArgs("vunl19_1", Condition{Enabled: true, DelayMs: 30, JitterMs: 5, LossPct: 2.5, DupPct: 1, RateKbps: 5000})
	want := "qdisc replace dev vunl19_1 root netem delay 30ms 5ms loss 2.5% duplicate 1% rate 5000kbit"
	got := ""
	for i, a := range onArgs {
		if i > 0 {
			got += " "
		}
		got += a
	}
	if got != want {
		t.Fatalf("BuildTCArgs on = %q, want %q", got, want)
	}
	offArgs := BuildTCArgs("vunl19_1", Condition{Enabled: false, DelayMs: 30})
	if len(offArgs) != 5 || offArgs[1] != "del" {
		t.Fatalf("unexpected disable args: %v", offArgs)
	}
}

func TestPutReplacesOmittedFieldsWithZero(t *testing.T) {
	s := NewStore(t.TempDir())
	first := Condition{Enabled: true, Iface: "vunl1_0", DelayMs: 40, JitterMs: 10, LossPct: 5, CorruptPct: 3, ReorderPct: 2, DupPct: 1, RateKbps: 5000}
	if err := s.Set("1", "1", first); err != nil {
		t.Fatalf("Set first: %v", err)
	}
	second := Condition{Enabled: true, Iface: "vunl1_0", RateKbps: 10000}
	if err := s.Set("1", "1", second); err != nil {
		t.Fatalf("Set second: %v", err)
	}
	got := s.Get("1", "1")
	if got.DelayMs != 0 || got.JitterMs != 0 || got.LossPct != 0 || got.CorruptPct != 0 || got.ReorderPct != 0 || got.DupPct != 0 || got.RateKbps != 10000 {
		t.Fatalf("PUT failed to reset omitted fields to 0: %+v", got)
	}
}
