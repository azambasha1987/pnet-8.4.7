//go:build linux

package netem

import (
	"fmt"
	"net"
	"os/exec"
)

func applyKernelNetEm(c Condition) (bool, string) {
	if c.Iface == "" {
		return false, ""
	}
	if err := ValidateIface(c.Iface); err != nil {
		return false, err.Error()
	}
	if _, err := net.InterfaceByName(c.Iface); err != nil {
		return false, fmt.Sprintf("interface %s not present: %v", c.Iface, err)
	}
	if c.Enabled {
		// Linux `tc qdisc replace ... root netem` preserves omitted options from an
		// existing netem qdisc (e.g. corrupt/reorder/rate). Clear the old root qdisc
		// first so HTTP PUT strictly resets omitted impairment fields to 0.
		_ = exec.Command("tc", "qdisc", "del", "dev", c.Iface, "root").Run()
	}
	args := BuildTCArgs(c.Iface, c)
	cmd := exec.Command("tc", args...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		if !c.Enabled {
			// Removing an absent root qdisc is benign.
			return false, ""
		}
		return false, fmt.Sprintf("tc %v failed: %v (%s)", args, err, string(out))
	}
	return c.Enabled, ""
}
