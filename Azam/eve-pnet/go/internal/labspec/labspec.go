package labspec

import (
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
)

// Lab is the canonical portable intermediate topology representation for lossless round-trips
// across .unl XML, PNetLab YAML, CML 2.11 YAML, and Containerlab .clab.yml.
type Lab struct {
	ID          string       `json:"id"`
	Name        string       `json:"name"`
	Version     string       `json:"version"`
	Description string       `json:"description,omitempty"`
	Nodes       []Node       `json:"nodes"`
	Links       []Link       `json:"links"`
	Annotations []Annotation `json:"annotations,omitempty"`
	Warnings    []string     `json:"warnings,omitempty"`
}

type Node struct {
	ID           string            `json:"id"`
	Name         string            `json:"name"`
	Template     string            `json:"template"`
	Image        string            `json:"image,omitempty"`
	CPU          int               `json:"cpu"`
	RAMMB        int               `json:"ram_mb"`
	DiskGB       float64           `json:"disk_gb,omitempty"`
	Left         int               `json:"left"`
	Top          int               `json:"top"`
	Priority     int               `json:"priority,omitempty"`
	Tags         []string          `json:"tags,omitempty"`
	Config       string            `json:"config,omitempty"`
	MgmtIP       string            `json:"mgmt_ip,omitempty"`
	UseInTestbed bool              `json:"use_in_testbed"`
	Labels       map[string]string `json:"labels,omitempty"`
}

type Link struct {
	ID     string `json:"id"`
	Src    string `json:"src"`
	SrcIf  string `json:"src_if"`
	Dst    string `json:"dst"`
	DstIf  string `json:"dst_if"`
	Label  string `json:"label,omitempty"`
	Hidden bool   `json:"hidden,omitempty"`
}

type Annotation struct {
	ID     string `json:"id"`
	Type   string `json:"type"` // text | rect | ellipse | line
	Text   string `json:"text,omitempty"`
	X      int    `json:"x"`
	Y      int    `json:"y"`
	Width  int    `json:"width,omitempty"`
	Height int    `json:"height,omitempty"`
	Color  string `json:"color,omitempty"`
}

// KSM savings factors grounded in Azam/Docs/All_7_Families_Before_After_RAM_Benchmark.md
// (cache=none + MALLOC_ARENA_MAX=2 + THP=never + KSM-burst + ZRAM).
var ksmFactors = map[string]float64{
	"nxosv9k":    0.85, // solo measured ~5,466 MiB / 6,144 MiB (0.89); copy 2+ drops to 0.34 via KSM sharing
	"cat9kv":     0.48,
	"cat9kvuadp": 0.48,
	"cat9kvq200": 0.48,
	"catmanager": 0.72,
	"c9800cl":    0.52,
	"vios":       0.55,
	"viosl2":     0.55,
	"csr1000v":   0.58,
	"c8000v":     0.58,
	"xrv9k":      0.62,
	"xrd":        0.55,
	"iol":        0.50,
	"veos":       0.52,
	"ceos":       0.55,
	"vmx":        0.65,
	"vsrx":       0.60,
	"ise":        0.78,
	"cvap":       0.55,
	"win":        0.65,
	"win10":      0.65,
	"winserver":  0.65,
	"docker":     0.60,
	"linux":      0.55,
	"ubuntu":     0.55,
	"alpine":     0.45,
}

// SizeReport compares naive nominal sizing (CML's model) vs. real PNetLab KSM-adjusted host RSS.
type SizeReport struct {
	NodeCount       int               `json:"node_count"`
	NominalVCPU     int               `json:"nominal_vcpu"`
	NominalRAMMB    int               `json:"nominal_ram_mb"`
	EstimatedRSSMB  int               `json:"estimated_rss_mb"`
	SavedRAMMB      int               `json:"saved_ram_mb"`
	EstimatedDiskGB float64           `json:"estimated_disk_gb"`
	PerFamilyRAMMB  map[string]int    `json:"per_family_ram_mb"`
	HostFit         []HostFitEstimate `json:"host_fit,omitempty"`
}

type HostCapacity struct {
	HostID   int    `json:"host_id"`
	Name     string `json:"name"`
	FreeRAM  int    `json:"free_ram_mb"`
	FreeCPU  int    `json:"free_cpu"`
	FreeDisk int    `json:"free_disk_gb"`
}

type HostFitEstimate struct {
	HostID         int      `json:"host_id"`
	Name           string   `json:"name"`
	FitsNominal    bool     `json:"fits_nominal"`
	FitsKSM        bool     `json:"fits_ksm"`
	AssignedNodes  []string `json:"assigned_nodes,omitempty"`
	ProjectedRSSMB int      `json:"projected_rss_mb"`
}

func ksmFactorFor(template string) float64 {
	t := strings.ToLower(strings.TrimSpace(template))
	if f, ok := ksmFactors[t]; ok {
		return f
	}
	for k, f := range ksmFactors {
		if strings.Contains(t, k) {
			return f
		}
	}
	return 0.65
}

func defaultRAM(n Node) int {
	if n.RAMMB > 0 {
		return n.RAMMB
	}
	switch strings.ToLower(n.Template) {
	case "nxosv9k":
		return 6144
	case "cat9kv", "cat9kvuadp", "cat9kvq200":
		return 18432
	case "catmanager":
		return 24576
	case "ise":
		return 16384
	case "c9800cl", "c8000v", "csr1000v":
		return 4096
	case "iol":
		return 512
	case "vios", "viosl2":
		return 1024
	default:
		return 2048
	}
}

// SizeLab computes nominal + KSM-adjusted RSS estimates and greedy best-fit cluster placements.
func SizeLab(lab Lab, hosts []HostCapacity) SizeReport {
	rep := SizeReport{
		NodeCount:      len(lab.Nodes),
		PerFamilyRAMMB: make(map[string]int),
	}
	familyCounts := make(map[string]int)
	var totalRSS float64
	for _, n := range lab.Nodes {
		ram := defaultRAM(n)
		cpu := n.CPU
		if cpu <= 0 {
			cpu = 1
		}
		disk := n.DiskGB
		if disk <= 0 {
			disk = 2.0
			if strings.Contains(strings.ToLower(n.Template), "ise") || strings.Contains(strings.ToLower(n.Template), "catmanager") {
				disk = 32.0
			} else if strings.Contains(strings.ToLower(n.Template), "nxos") || strings.Contains(strings.ToLower(n.Template), "cat9") {
				disk = 8.0
			}
		}
		rep.NominalVCPU += cpu
		rep.NominalRAMMB += ram
		rep.EstimatedDiskGB += disk
		fam := strings.ToLower(n.Template)
		if fam == "" {
			fam = "generic"
		}
		familyCounts[fam]++
		// First copy of an image pays higher base; subsequent identical copies share more pages via KSM.
		factor := ksmFactorFor(fam)
		if familyCounts[fam] > 1 {
			if fam == "nxosv9k" {
				factor = 0.34
			} else {
				factor *= 0.82
			}
		}
		nodeRSS := float64(ram) * factor
		totalRSS += nodeRSS
		rep.PerFamilyRAMMB[fam] += int(math.Round(nodeRSS))
	}
	rep.EstimatedRSSMB = int(math.Round(totalRSS))
	rep.SavedRAMMB = rep.NominalRAMMB - rep.EstimatedRSSMB
	rep.EstimatedDiskGB = math.Round(rep.EstimatedDiskGB*10) / 10

	if len(hosts) > 0 {
		rem := make([]int, len(hosts))
		fits := make([]HostFitEstimate, len(hosts))
		for i, h := range hosts {
			rem[i] = h.FreeRAM
			fits[i] = HostFitEstimate{
				HostID:      h.HostID,
				Name:        h.Name,
				FitsNominal: h.FreeRAM >= rep.NominalRAMMB,
				FitsKSM:     h.FreeRAM >= rep.EstimatedRSSMB,
			}
		}
		seenFit := make(map[string]int)
		for _, n := range lab.Nodes {
			fam := strings.ToLower(n.Template)
			if fam == "" {
				fam = "generic"
			}
			seenFit[fam]++
			f := ksmFactorFor(fam)
			if seenFit[fam] > 1 {
				if fam == "nxosv9k" {
					f = 0.34
				} else {
					f *= 0.82
				}
			}
			need := int(math.Round(float64(defaultRAM(n)) * f))
			best := 0
			for i := 1; i < len(hosts); i++ {
				if rem[i] > rem[best] {
					best = i
				}
			}
			fits[best].AssignedNodes = append(fits[best].AssignedNodes, n.Name)
			fits[best].ProjectedRSSMB += need
			rem[best] -= need
		}
		rep.HostFit = fits
	}
	return rep
}

// --- Mapping tables between PNetLab templates, CML 2.11 node_definitions, and Containerlab kinds ---

var pnetToCML = map[string]string{
	"iol":        "iol-xe",
	"vios":       "iosv",
	"viosl2":     "iosvl2",
	"nxosv9k":    "nxosv9000",
	"csr1000v":   "csr1000v",
	"c8000v":     "cat8000v",
	"cat9kv":     "cat9000v-uadp",
	"c9800cl":    "cat9800-cl",
	"xrv9k":      "iosxrv9000",
	"xrd":        "ios-xrd",
	"asav":       "asav",
	"ftd7":       "ftdv",
	"fmc7":       "fmcv",
	"ise":        "ise",
	"ubuntu":     "ubuntu",
	"alpine":     "alpine",
	"linux":      "server",
	"kali":       "kali",
	"cvap":       "vap",
	"wificlient": "wireless-client",
}

var cmlToPnet = func() map[string]string {
	m := make(map[string]string, len(pnetToCML))
	for k, v := range pnetToCML {
		m[v] = k
	}
	m["iol-l2"] = "iol"
	m["ioll2"] = "iol"
	m["nxosv"] = "nxosv9k"
	m["cat9000v-q200"] = "cat9kvq200"
	m["desktop"] = "linux"
	m["server"] = "linux"
	return m
}()

var pnetToClab = map[string]string{
	"ceos":    "ceos",
	"veos":    "ceos",
	"srlinux": "nokia_srlinux",
	"xrd":     "cisco_xrd",
	"c8000v":  "cisco_c8000v",
	"nxosv9k": "cisco_n9kv",
	"vmx":     "juniper_vmx",
	"vsrx":    "juniper_vsrx",
	"linux":   "linux",
	"ubuntu":  "linux",
	"alpine":  "linux",
}

var clabToPnet = map[string]string{
	"ceos":          "ceos",
	"arista_ceos":   "ceos",
	"nokia_srlinux": "srlinux",
	"cisco_xrd":     "xrd",
	"cisco_c8000v":  "c8000v",
	"cisco_n9kv":    "nxosv9k",
	"juniper_vmx":   "vmx",
	"juniper_vsrx":  "vsrx",
	"linux":         "linux",
}

// Export formats Lab into pnet-yaml, cml-yaml (CML 2.11 schema 0.3.2), or clab-yaml (Containerlab).
func Export(lab Lab, format string) (string, error) {
	switch strings.ToLower(strings.TrimSpace(format)) {
	case "", "pnet-yaml", "yaml":
		return exportPNetYAML(lab), nil
	case "cml-yaml", "cml":
		return exportCMLYAML(lab), nil
	case "clab-yaml", "clab":
		return exportClabYAML(lab), nil
	case "unl", "xml":
		return exportUNL(lab), nil
	default:
		return "", errors.New("unsupported export format: " + format)
	}
}

func xmlEsc(s string) string {
	var sb strings.Builder
	_ = xml.EscapeText(&sb, []byte(s))
	return sb.String()
}

func exportUNL(lab Lab) string {
	id := orDefault(lab.ID, "00000000-0000-4000-8000-000000000001")
	name := orDefault(lab.Name, "PNetLab Topology")
	ver := orDefault(lab.Version, "1")
	var sb strings.Builder
	sb.WriteString(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` + "\n")
	fmt.Fprintf(&sb, `<lab name="%s" id="%s" version="%s" scripttimeout="300" lock="0">`+"\n", xmlEsc(name), xmlEsc(id), xmlEsc(ver))
	if lab.Description != "" {
		fmt.Fprintf(&sb, "  <description>%s</description>\n", xmlEsc(lab.Description))
	}
	sb.WriteString("  <topology>\n    <nodes>\n")
	// Build per-node interfaces connected to synthetic bridge network IDs.
	nodeIfs := map[string][]struct {
		ifID  int
		ifNm  string
		netID int
	}{}
	for i, lk := range lab.Links {
		nid := i + 1
		sID := parseIfIndex(lk.SrcIf, len(nodeIfs[lk.Src]))
		dID := parseIfIndex(lk.DstIf, len(nodeIfs[lk.Dst]))
		nodeIfs[lk.Src] = append(nodeIfs[lk.Src], struct {
			ifID  int
			ifNm  string
			netID int
		}{sID, orDefault(lk.SrcIf, fmt.Sprintf("e%d", sID)), nid})
		nodeIfs[lk.Dst] = append(nodeIfs[lk.Dst], struct {
			ifID  int
			ifNm  string
			netID int
		}{dID, orDefault(lk.DstIf, fmt.Sprintf("e%d", dID)), nid})
	}
	for i, n := range lab.Nodes {
		nid := orDefault(n.ID, strconv.Itoa(i+1))
		ethCount := len(nodeIfs[nid])
		if ethCount < 4 {
			ethCount = 4
		}
		ntype := "qemu"
		if strings.Contains(strings.ToLower(n.Template), "iol") {
			ntype = "iol"
		}
		fmt.Fprintf(&sb, `      <node id="%s" name="%s" type="%s" template="%s" image="%s" console="telnet" cpu="%d" ram="%d" ethernet="%d" left="%d" top="%d">`+"\n",
			xmlEsc(nid), xmlEsc(n.Name), ntype, xmlEsc(n.Template), xmlEsc(n.Image), max1(n.CPU), defaultRAM(n), ethCount, n.Left, n.Top)
		for _, iface := range nodeIfs[nid] {
			fmt.Fprintf(&sb, `        <interface id="%d" name="%s" type="ethernet" network_id="%d"/>`+"\n", iface.ifID, xmlEsc(iface.ifNm), iface.netID)
		}
		sb.WriteString("      </node>\n")
	}
	sb.WriteString("    </nodes>\n    <networks>\n")
	for i, lk := range lab.Links {
		nid := i + 1
		lbl := orDefault(lk.Label, fmt.Sprintf("Net-%d", nid))
		fmt.Fprintf(&sb, `      <network id="%d" type="bridge" name="%s" left="0" top="0" visibility="0"/>`+"\n", nid, xmlEsc(lbl))
	}
	sb.WriteString("    </networks>\n  </topology>\n</lab>\n")
	return sb.String()
}

func parseIfIndex(name string, fallback int) int {
	digits := ""
	for i := len(name) - 1; i >= 0; i-- {
		if name[i] >= '0' && name[i] <= '9' {
			digits = string(name[i]) + digits
		} else if digits != "" {
			break
		}
	}
	if n, err := strconv.Atoi(digits); err == nil && n >= 0 {
		return n
	}
	return fallback
}

func yamlQuote(s string) string {
	s = strings.ReplaceAll(s, `\`, `\\`)
	s = strings.ReplaceAll(s, `"`, `\"`)
	return `"` + s + `"`
}

func writeBlock(sb *strings.Builder, indent, text string) {
	for _, ln := range strings.Split(strings.ReplaceAll(text, "\r", ""), "\n") {
		sb.WriteString(indent)
		sb.WriteString(ln)
		sb.WriteByte('\n')
	}
}

func exportPNetYAML(lab Lab) string {
	var sb strings.Builder
	sb.WriteString("schema: pnetlab/v2\n")
	fmt.Fprintf(&sb, "id: %s\nname: %s\nversion: %s\n", yamlQuote(lab.ID), yamlQuote(lab.Name), yamlQuote(orDefault(lab.Version, "1")))
	if lab.Description != "" {
		fmt.Fprintf(&sb, "description: %s\n", yamlQuote(lab.Description))
	}
	sb.WriteString("nodes:\n")
	for _, n := range lab.Nodes {
		fmt.Fprintf(&sb, "  - id: %s\n    name: %s\n    template: %s\n", yamlQuote(n.ID), yamlQuote(n.Name), yamlQuote(n.Template))
		if n.Image != "" {
			fmt.Fprintf(&sb, "    image: %s\n", yamlQuote(n.Image))
		}
		fmt.Fprintf(&sb, "    cpu: %d\n    ram_mb: %d\n    left: %d\n    top: %d\n", max1(n.CPU), defaultRAM(n), n.Left, n.Top)
		if n.Priority > 0 {
			fmt.Fprintf(&sb, "    priority: %d\n", n.Priority)
		}
		if len(n.Tags) > 0 {
			fmt.Fprintf(&sb, "    tags: [%s]\n", joinQuoted(n.Tags))
		}
		if n.Config != "" {
			sb.WriteString("    config: |\n")
			writeBlock(&sb, "      ", n.Config)
		}
	}
	sb.WriteString("links:\n")
	for _, l := range lab.Links {
		fmt.Fprintf(&sb, "  - id: %s\n    src: %s\n    src_if: %s\n    dst: %s\n    dst_if: %s\n",
			yamlQuote(l.ID), yamlQuote(l.Src), yamlQuote(l.SrcIf), yamlQuote(l.Dst), yamlQuote(l.DstIf))
	}
	if len(lab.Annotations) > 0 {
		sb.WriteString("annotations:\n")
		for _, a := range lab.Annotations {
			fmt.Fprintf(&sb, "  - id: %s\n    type: %s\n    text: %s\n    x: %d\n    y: %d\n",
				yamlQuote(a.ID), yamlQuote(a.Type), yamlQuote(a.Text), a.X, a.Y)
		}
	}
	return sb.String()
}

func exportCMLYAML(lab Lab) string {
	var sb strings.Builder
	sb.WriteString("lab:\n")
	fmt.Fprintf(&sb, "  title: %s\n  version: \"0.3.2\"\n  description: %s\n", yamlQuote(lab.Name), yamlQuote(lab.Description))
	sb.WriteString("nodes:\n")
	for _, n := range lab.Nodes {
		ndef, ok := pnetToCML[strings.ToLower(n.Template)]
		if !ok {
			ndef = n.Template
		}
		fmt.Fprintf(&sb, "  - id: %s\n    label: %s\n    node_definition: %s\n    x: %d\n    y: %d\n    cpus: %d\n    ram: %d\n",
			yamlQuote("n"+n.ID), yamlQuote(n.Name), yamlQuote(ndef), n.Left, n.Top, max1(n.CPU), defaultRAM(n))
		if len(n.Tags) > 0 {
			fmt.Fprintf(&sb, "    tags: [%s]\n", joinQuoted(n.Tags))
		}
		if n.Priority > 0 {
			fmt.Fprintf(&sb, "    boot_priority: %d\n", n.Priority)
		}
		if n.Config != "" {
			sb.WriteString("    configuration: |\n")
			writeBlock(&sb, "      ", n.Config)
		}
	}
	sb.WriteString("links:\n")
	for _, l := range lab.Links {
		fmt.Fprintf(&sb, "  - id: %s\n    n1: %s\n    i1: %s\n    n2: %s\n    i2: %s\n",
			yamlQuote(l.ID), yamlQuote("n"+l.Src), yamlQuote(l.SrcIf), yamlQuote("n"+l.Dst), yamlQuote(l.DstIf))
	}
	if len(lab.Annotations) > 0 {
		sb.WriteString("annotations:\n")
		for _, a := range lab.Annotations {
			fmt.Fprintf(&sb, "  - type: %s\n    text: %s\n    x1: %d\n    y1: %d\n",
				yamlQuote(a.Type), yamlQuote(a.Text), a.X, a.Y)
		}
	}
	return sb.String()
}

func exportClabYAML(lab Lab) string {
	var sb strings.Builder
	fmt.Fprintf(&sb, "name: %s\ntopology:\n  nodes:\n", yamlQuote(strings.ReplaceAll(strings.ToLower(lab.Name), " ", "-")))
	nameByID := make(map[string]string, len(lab.Nodes))
	for _, n := range lab.Nodes {
		nameByID[n.ID] = n.Name
		kind, ok := pnetToClab[strings.ToLower(n.Template)]
		if !ok {
			kind = "linux"
		}
		fmt.Fprintf(&sb, "    %s:\n      kind: %s\n", n.Name, kind)
		if n.Image != "" {
			fmt.Fprintf(&sb, "      image: %s\n", yamlQuote(n.Image))
		}
	}
	sb.WriteString("  links:\n")
	for _, l := range lab.Links {
		sn := orDefault(nameByID[l.Src], l.Src)
		dn := orDefault(nameByID[l.Dst], l.Dst)
		fmt.Fprintf(&sb, "    - endpoints: [\"%s:%s\", \"%s:%s\"]\n", sn, l.SrcIf, dn, l.DstIf)
	}
	return sb.String()
}

// Import auto-detects pnet-yaml, cml-yaml, clab-yaml, or .unl XML and parses into Lab.
func Import(raw string, format string) (Lab, error) {
	f := strings.ToLower(strings.TrimSpace(format))
	if f == "" || f == "auto" {
		switch {
		case strings.HasPrefix(strings.TrimSpace(raw), "<"):
			f = "unl"
		case strings.Contains(raw, "schema: pnetlab/v2"):
			f = "pnet-yaml"
		case strings.Contains(raw, "node_definition:"):
			f = "cml-yaml"
		case strings.Contains(raw, "topology:") && strings.Contains(raw, "endpoints:"):
			f = "clab-yaml"
		default:
			f = "pnet-yaml"
		}
	}
	switch f {
	case "unl":
		return importUNL(raw)
	case "pnet-yaml", "yaml":
		return importSimpleYAML(raw, "pnet")
	case "cml-yaml", "cml":
		return importSimpleYAML(raw, "cml")
	case "clab-yaml", "clab":
		return importClabYAML(raw)
	default:
		return Lab{}, errors.New("unsupported import format: " + f)
	}
}

func importUNL(raw string) (Lab, error) {
	type xmlIf struct {
		ID        string `xml:"id,attr"`
		Name      string `xml:"name,attr"`
		NetworkID string `xml:"network_id,attr"`
	}
	type xmlNode struct {
		ID         string  `xml:"id,attr"`
		Name       string  `xml:"name,attr"`
		Template   string  `xml:"template,attr"`
		Image      string  `xml:"image,attr"`
		CPU        int     `xml:"cpu,attr"`
		RAM        int     `xml:"ram,attr"`
		Left       int     `xml:"left,attr"`
		Top        int     `xml:"top,attr"`
		Interfaces []xmlIf `xml:"interface"`
	}
	type xmlLab struct {
		ID          string    `xml:"id,attr"`
		Name        string    `xml:"name,attr"`
		Version     string    `xml:"version,attr"`
		Description string    `xml:"description"`
		Nodes       []xmlNode `xml:"topology>nodes>node"`
	}
	var xl xmlLab
	if err := xml.Unmarshal([]byte(raw), &xl); err != nil {
		return Lab{}, err
	}
	out := Lab{ID: xl.ID, Name: xl.Name, Version: xl.Version, Description: xl.Description}
	type ep struct{ nodeID, ifName string }
	netMap := map[string][]ep{}
	for _, n := range xl.Nodes {
		out.Nodes = append(out.Nodes, Node{
			ID: n.ID, Name: n.Name, Template: n.Template, Image: n.Image,
			CPU: max1(n.CPU), RAMMB: n.RAM, Left: n.Left, Top: n.Top, UseInTestbed: true,
		})
		for _, iface := range n.Interfaces {
			if iface.NetworkID != "" && iface.NetworkID != "0" {
				ifNm := iface.Name
				if ifNm == "" {
					ifNm = "e" + iface.ID
				}
				netMap[iface.NetworkID] = append(netMap[iface.NetworkID], ep{n.ID, ifNm})
			}
		}
	}
	netKeys := make([]string, 0, len(netMap))
	for k := range netMap {
		netKeys = append(netKeys, k)
	}
	sort.Strings(netKeys)
	for _, nk := range netKeys {
		eps := netMap[nk]
		if len(eps) == 2 {
			out.Links = append(out.Links, Link{
				ID: nk, Src: eps[0].nodeID, SrcIf: eps[0].ifName,
				Dst: eps[1].nodeID, DstIf: eps[1].ifName,
			})
		}
	}
	return out, nil
}

func unquote(v string) string {
	v = strings.TrimSpace(v)
	if len(v) >= 2 && ((v[0] == '"' && v[len(v)-1] == '"') || (v[0] == '\'' && v[len(v)-1] == '\'')) {
		v = v[1 : len(v)-1]
	}
	return strings.ReplaceAll(v, `\"`, `"`)
}

func importSimpleYAML(raw, kind string) (Lab, error) {
	lab := Lab{Version: "1"}
	section := ""
	var curNode *Node
	var curLink *Link
	inConfig := false
	flush := func() {
		if curNode != nil {
			lab.Nodes = append(lab.Nodes, *curNode)
			curNode = nil
		}
		if curLink != nil {
			lab.Links = append(lab.Links, *curLink)
			curLink = nil
		}
	}
	for _, line := range strings.Split(strings.ReplaceAll(raw, "\r", ""), "\n") {
		trim := strings.TrimSpace(line)
		if trim == "" || strings.HasPrefix(trim, "#") {
			if inConfig && curNode != nil {
				curNode.Config += "\n"
			}
			continue
		}
		if inConfig && strings.HasPrefix(line, "      ") && curNode != nil {
			curNode.Config += strings.TrimPrefix(line, "      ") + "\n"
			continue
		}
		inConfig = false
		if !strings.HasPrefix(line, " ") {
			flush()
			switch {
			case strings.HasPrefix(trim, "nodes:"):
				section = "nodes"
			case strings.HasPrefix(trim, "links:"):
				section = "links"
			case strings.HasPrefix(trim, "annotations:"):
				section = "annotations"
			case strings.HasPrefix(trim, "name:"):
				lab.Name = unquote(strings.TrimPrefix(trim, "name:"))
			case strings.HasPrefix(trim, "id:"):
				lab.ID = unquote(strings.TrimPrefix(trim, "id:"))
			case strings.HasPrefix(trim, "description:"):
				lab.Description = unquote(strings.TrimPrefix(trim, "description:"))
			case strings.HasPrefix(trim, "lab:"):
				section = "lab"
			}
			continue
		}
		if section == "lab" {
			if strings.HasPrefix(trim, "title:") {
				lab.Name = unquote(strings.TrimPrefix(trim, "title:"))
			} else if strings.HasPrefix(trim, "description:") {
				lab.Description = unquote(strings.TrimPrefix(trim, "description:"))
			}
			continue
		}
		if strings.HasPrefix(trim, "- ") {
			flush()
			trim = strings.TrimPrefix(trim, "- ")
			if section == "nodes" {
				curNode = &Node{UseInTestbed: true}
			} else if section == "links" {
				curLink = &Link{}
			}
		}
		k, v, ok := strings.Cut(trim, ":")
		if !ok {
			continue
		}
		k = strings.TrimSpace(k)
		v = strings.TrimSpace(v)
		if section == "nodes" && curNode != nil {
			switch k {
			case "id":
				curNode.ID = strings.TrimPrefix(unquote(v), "n")
			case "name", "label":
				curNode.Name = unquote(v)
			case "template":
				curNode.Template = unquote(v)
			case "node_definition":
				ndef := unquote(v)
				if mapped, ok := cmlToPnet[strings.ToLower(ndef)]; ok {
					curNode.Template = mapped
				} else {
					curNode.Template = ndef
					lab.Warnings = append(lab.Warnings, "unmapped CML node_definition: "+ndef)
				}
			case "image":
				curNode.Image = unquote(v)
			case "cpu", "cpus":
				curNode.CPU, _ = strconv.Atoi(v)
			case "ram_mb", "ram":
				curNode.RAMMB, _ = strconv.Atoi(v)
			case "left", "x":
				curNode.Left, _ = strconv.Atoi(v)
			case "top", "y":
				curNode.Top, _ = strconv.Atoi(v)
			case "priority", "boot_priority":
				curNode.Priority, _ = strconv.Atoi(v)
			case "tags":
				inner := strings.Trim(v, "[]")
				for _, part := range strings.Split(inner, ",") {
					if t := unquote(part); t != "" {
						curNode.Tags = append(curNode.Tags, t)
					}
				}
			case "config", "configuration":
				inConfig = true
			}
		} else if section == "links" && curLink != nil {
			switch k {
			case "id":
				curLink.ID = unquote(v)
			case "src", "n1":
				curLink.Src = strings.TrimPrefix(unquote(v), "n")
			case "src_if", "i1":
				curLink.SrcIf = unquote(v)
			case "dst", "n2":
				curLink.Dst = strings.TrimPrefix(unquote(v), "n")
			case "dst_if", "i2":
				curLink.DstIf = unquote(v)
			}
		}
	}
	flush()
	if kind == "cml" {
		for i := range lab.Nodes {
			lab.Nodes[i].Config = strings.TrimRight(lab.Nodes[i].Config, "\n")
		}
	} else {
		for i := range lab.Nodes {
			lab.Nodes[i].Config = strings.TrimRight(lab.Nodes[i].Config, "\n")
		}
	}
	return lab, nil
}

func importClabYAML(raw string) (Lab, error) {
	lab := Lab{Version: "1"}
	inNodes, inLinks := false, false
	var cur *Node
	nextID := 1
	idByName := map[string]string{}
	for _, line := range strings.Split(strings.ReplaceAll(raw, "\r", ""), "\n") {
		trim := strings.TrimSpace(line)
		if trim == "" || strings.HasPrefix(trim, "#") {
			continue
		}
		if strings.HasPrefix(line, "name:") {
			lab.Name = unquote(strings.TrimPrefix(line, "name:"))
		} else if trim == "nodes:" {
			inNodes, inLinks = true, false
		} else if trim == "links:" {
			if cur != nil {
				lab.Nodes = append(lab.Nodes, *cur)
				cur = nil
			}
			inNodes, inLinks = false, true
		} else if inNodes {
			indent := len(line) - len(strings.TrimLeft(line, " "))
			if indent == 4 && strings.HasSuffix(trim, ":") {
				if cur != nil {
					lab.Nodes = append(lab.Nodes, *cur)
				}
				name := strings.TrimSuffix(trim, ":")
				id := strconv.Itoa(nextID)
				nextID++
				idByName[name] = id
				cur = &Node{ID: id, Name: name, Template: "linux", CPU: 1, UseInTestbed: true}
			} else if cur != nil {
				k, v, ok := strings.Cut(trim, ":")
				if ok {
					switch strings.TrimSpace(k) {
					case "kind":
						kd := unquote(v)
						if mp, ok := clabToPnet[strings.ToLower(kd)]; ok {
							cur.Template = mp
						} else {
							cur.Template = kd
							lab.Warnings = append(lab.Warnings, "unmapped clab kind: "+kd)
						}
					case "image":
						cur.Image = unquote(v)
					}
				}
			}
		} else if inLinks && strings.Contains(trim, "endpoints:") {
			_, v, _ := strings.Cut(trim, "endpoints:")
			inner := strings.Trim(strings.TrimSpace(v), "[]")
			parts := strings.Split(inner, ",")
			if len(parts) == 2 {
				sa, si, _ := strings.Cut(unquote(parts[0]), ":")
				da, di, _ := strings.Cut(unquote(parts[1]), ":")
				lab.Links = append(lab.Links, Link{
					ID:    fmt.Sprintf("l%d", len(lab.Links)+1),
					Src:   orDefault(idByName[sa], sa),
					SrcIf: si,
					Dst:   orDefault(idByName[da], da),
					DstIf: di,
				})
			}
		}
	}
	if cur != nil {
		lab.Nodes = append(lab.Nodes, *cur)
	}
	return lab, nil
}

// GenerateTestbed renders automation inventory for pyats, nornir, ansible, sshconfig, or json.
func GenerateTestbed(lab Lab, format string, l3Map map[string]string) (string, error) {
	nodes := make([]Node, 0, len(lab.Nodes))
	for _, n := range lab.Nodes {
		if n.UseInTestbed {
			nodes = append(nodes, n)
		}
	}
	sort.Slice(nodes, func(i, j int) bool { return nodes[i].Name < nodes[j].Name })
	var sb strings.Builder
	switch strings.ToLower(strings.TrimSpace(format)) {
	case "pyats":
		fmt.Fprintf(&sb, "testbed:\n  name: %s\ndevices:\n", yamlQuote(lab.Name))
		for _, n := range nodes {
			ip := orDefault(l3Map[n.ID], orDefault(n.MgmtIP, "127.0.0.1"))
			fmt.Fprintf(&sb, "  %s:\n    os: %s\n    type: %s\n    connections:\n      cli:\n        protocol: ssh\n        ip: %s\n", n.Name, n.Template, n.Template, ip)
		}
	case "nornir":
		for _, n := range nodes {
			ip := orDefault(l3Map[n.ID], orDefault(n.MgmtIP, "127.0.0.1"))
			fmt.Fprintf(&sb, "%s:\n  hostname: %s\n  platform: %s\n  groups: [%s]\n", n.Name, ip, n.Template, joinQuoted(append([]string{n.Template}, n.Tags...)))
		}
	case "ansible":
		sb.WriteString("[pnetlab]\n")
		for _, n := range nodes {
			ip := orDefault(l3Map[n.ID], orDefault(n.MgmtIP, "127.0.0.1"))
			fmt.Fprintf(&sb, "%s ansible_host=%s ansible_network_os=%s\n", n.Name, ip, n.Template)
		}
	case "sshconfig":
		for _, n := range nodes {
			ip := orDefault(l3Map[n.ID], orDefault(n.MgmtIP, "127.0.0.1"))
			fmt.Fprintf(&sb, "Host %s\n  HostName %s\n  StrictHostKeyChecking no\n\n", n.Name, ip)
		}
	case "json":
		type jsonDevice struct {
			ID       string   `json:"id"`
			Name     string   `json:"name"`
			Template string   `json:"template"`
			MgmtIP   string   `json:"mgmt_ip"`
			Tags     []string `json:"tags"`
		}
		devs := make([]jsonDevice, 0, len(nodes))
		for _, n := range nodes {
			tags := make([]string, len(n.Tags))
			copy(tags, n.Tags)
			devs = append(devs, jsonDevice{
				ID:       n.ID,
				Name:     n.Name,
				Template: n.Template,
				MgmtIP:   orDefault(l3Map[n.ID], orDefault(n.MgmtIP, "127.0.0.1")),
				Tags:     tags,
			})
		}
		b, err := json.MarshalIndent(struct {
			Name    string       `json:"name"`
			Devices []jsonDevice `json:"devices"`
		}{Name: lab.Name, Devices: devs}, "", "  ")
		if err != nil {
			return "", err
		}
		return string(b) + "\n", nil
	default:
		return "", errors.New("unsupported testbed format: " + format)
	}
	return sb.String(), nil
}

func joinQuoted(items []string) string {
	out := make([]string, len(items))
	for i, s := range items {
		out[i] = yamlQuote(s)
	}
	return strings.Join(out, ", ")
}

func max1(v int) int {
	if v <= 0 {
		return 1
	}
	return v
}

func orDefault(v, d string) string {
	if strings.TrimSpace(v) == "" {
		return d
	}
	return v
}
