//go:build !linux

package netem

func applyKernelNetEm(c Condition) (bool, string) {
	if c.Iface == "" {
		return false, ""
	}
	if err := ValidateIface(c.Iface); err != nil {
		return false, err.Error()
	}
	return false, "kernel tc-netem is linux-only"
}
