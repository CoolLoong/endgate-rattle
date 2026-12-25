package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"time"

	"golang.org/x/sys/unix"
)

type ProcStatus struct {
	VmHWMKiB   uint64 `json:"vm_hwm_kib"`
	VmRSSKiB   uint64 `json:"vm_rss_kib"`
	VolCtxt    uint64 `json:"vol_ctxt"`
	NonVolCtxt uint64 `json:"nonvol_ctxt"`
}

type RoundStats struct {
	WallMS           float64 `json:"wall_ms"`
	CPUSec           float64 `json:"cpu_sec"`
	MeanRSSMiB       float64 `json:"mean_rss_mib"`
	WindowPeakRSSMiB float64 `json:"window_peak_rss_mib"`
	VmHWMMiB         float64 `json:"vm_hwm_mib"`
	VolCtxt          uint64  `json:"vol_ctxt"`
	NonVolCtxt       uint64  `json:"nonvol_ctxt"`
}

type LatencyStats struct {
	Samples int    `json:"samples"`
	P50US   uint64 `json:"p50_us"`
	P95US   uint64 `json:"p95_us"`
	P99US   uint64 `json:"p99_us"`
	P999US  uint64 `json:"p999_us"`
	MaxUS   uint64 `json:"max_us"`
}

type ScenarioReport struct {
	Scenario         string         `json:"scenario"`
	Target           string         `json:"target"`
	Protocol         int32          `json:"protocol"`
	Status           string         `json:"status"`
	Error            string         `json:"error,omitempty"`
	Players          int            `json:"players"`
	Rounds           []RoundStats   `json:"rounds"`
	MedianWallMS     float64        `json:"median_wall_ms"`
	MedianCPUSec     float64        `json:"median_cpu_sec"`
	MedianMeanRSSMiB float64        `json:"median_mean_rss_mib"`
	MaxVmHWMMiB      float64        `json:"max_vm_hwm_mib"`
	ThroughputMiBS   *float64       `json:"throughput_mib_s,omitempty"`
	ThroughputPktS   *float64       `json:"throughput_pkt_s,omitempty"`
	Latency          *LatencyStats  `json:"latency,omitempty"`
	Extra            map[string]any `json:"extra,omitempty"`
}

type FullReport struct {
	Platform       string           `json:"platform"`
	HostCPUs       int              `json:"host_cpus"`
	AvailCPUs      string           `json:"avail_cpus"`
	Target         string           `json:"target"`
	BaselineCommit string           `json:"baseline_commit,omitempty"`
	BinarySHA256   string           `json:"binary_sha256,omitempty"`
	Protocol       int32            `json:"protocol"`
	GameVersion    string           `json:"game_version"`
	ProxyCPUs      string           `json:"proxy_cpus"`
	BenchCPUs      string           `json:"bench_cpus"`
	TotalWallSec   float64          `json:"total_wall_sec"`
	Scenarios      []ScenarioReport `json:"scenarios"`
}

type BaselineTarget struct {
	BazelTarget  string `json:"bazel_target"`
	Repo         string `json:"repo"`
	Commit       string `json:"commit"`
	ArchiveURL   string `json:"archive_url"`
	Patch        string `json:"patch"`
	PatchSHA256  string `json:"patch_sha256"`
	BuildCmd     string `json:"build_cmd"`
	Workdir      string `json:"workdir"`
	Binary       string `json:"binary"`
	BinarySHA256 string `json:"binary_sha256"`
}

type BaselinesManifest struct {
	Platform    string                    `json:"platform"`
	Protocol    int32                     `json:"protocol"`
	GameVersion string                    `json:"game_version"`
	Targets     map[string]BaselineTarget `json:"targets"`
}

func parseCPUList(spec string) ([]int, error) {
	spec = strings.TrimSpace(spec)
	if spec == "" {
		return nil, nil
	}
	seen := make(map[int]struct{})
	var cpus []int
	for _, part := range strings.Split(spec, ",") {
		part = strings.TrimSpace(part)
		if part == "" {
			continue
		}
		if loStr, hiStr, ok := strings.Cut(part, "-"); ok {
			lo, err1 := strconv.Atoi(strings.TrimSpace(loStr))
			hi, err2 := strconv.Atoi(strings.TrimSpace(hiStr))
			if err1 != nil || err2 != nil || lo < 0 || hi < lo {
				return nil, fmt.Errorf("invalid cpu range %q", part)
			}
			for id := lo; id <= hi; id++ {
				if _, dup := seen[id]; !dup {
					seen[id] = struct{}{}
					cpus = append(cpus, id)
				}
			}
		} else {
			id, err := strconv.Atoi(part)
			if err != nil || id < 0 {
				return nil, fmt.Errorf("invalid cpu id %q", part)
			}
			if _, dup := seen[id]; !dup {
				seen[id] = struct{}{}
				cpus = append(cpus, id)
			}
		}
	}
	slices.Sort(cpus)
	return cpus, nil
}

func formatCPUList(cpus []int) string {
	if len(cpus) == 0 {
		return ""
	}
	sorted := slices.Clone(cpus)
	slices.Sort(sorted)
	var parts []string
	start, prev := sorted[0], sorted[0]
	flush := func(a, b int) {
		if a == b {
			parts = append(parts, strconv.Itoa(a))
		} else {
			parts = append(parts, fmt.Sprintf("%d-%d", a, b))
		}
	}
	for _, id := range sorted[1:] {
		if id == prev+1 {
			prev = id
			continue
		}
		flush(start, prev)
		start, prev = id, id
	}
	flush(start, prev)
	return strings.Join(parts, ",")
}

func detectAvailableCPUs() []int {
	if data, err := os.ReadFile("/proc/self/status"); err == nil {
		for _, line := range strings.Split(string(data), "\n") {
			if strings.HasPrefix(line, "Cpus_allowed_list:") {
				val := strings.TrimSpace(strings.TrimPrefix(line, "Cpus_allowed_list:"))
				if cpus, err := parseCPUList(val); err == nil && len(cpus) > 0 {
					return cpus
				}
			}
		}
	}
	n := runtime.NumCPU()
	if n < 1 {
		n = 1
	}
	out := make([]int, n)
	for i := range out {
		out[i] = i
	}
	return out
}

func subtractCPUs(all, remove []int) []int {
	rem := make(map[int]struct{}, len(remove))
	for _, id := range remove {
		rem[id] = struct{}{}
	}
	var out []int
	for _, id := range all {
		if _, drop := rem[id]; !drop {
			out = append(out, id)
		}
	}
	return out
}

func planCPUPartition(avail []int, proxyFlag, benchFlag string) (string, string, []int, error) {
	pArg := strings.TrimSpace(proxyFlag)
	bArg := strings.TrimSpace(benchFlag)
	pAuto := pArg == "" || strings.EqualFold(pArg, "auto")
	bAuto := bArg == "" || strings.EqualFold(bArg, "auto")
	pNone := strings.EqualFold(pArg, "none")
	bNone := strings.EqualFold(bArg, "none")

	var proxyIDs, benchIDs []int
	var err error
	if !pAuto && !pNone {
		proxyIDs, err = parseCPUList(pArg)
		if err != nil {
			return "", "", nil, fmt.Errorf("parse -proxy-cpus: %w", err)
		}
	}
	if !bAuto && !bNone {
		benchIDs, err = parseCPUList(bArg)
		if err != nil {
			return "", "", nil, fmt.Errorf("parse -bench-cpus: %w", err)
		}
	}

	if pAuto && bAuto {
		n := len(avail)
		if n >= 2 {
			proxyCount := (n + 2) / 3
			if proxyCount < 1 {
				proxyCount = 1
			}
			if proxyCount > 8 {
				proxyCount = 8
			}
			if proxyCount >= n {
				proxyCount = n - 1
			}
			proxyIDs = avail[:proxyCount]
			benchIDs = avail[proxyCount:]
		}
	} else if !pAuto && bAuto {
		if len(proxyIDs) > 0 {
			rest := subtractCPUs(avail, proxyIDs)
			if len(rest) > 0 {
				benchIDs = rest
			}
		}
	} else if pAuto && !bAuto {
		if len(benchIDs) > 0 {
			rest := subtractCPUs(avail, benchIDs)
			if len(rest) > 0 {
				proxyCount := len(rest)
				if proxyCount > 8 {
					proxyCount = 8
				}
				proxyIDs = rest[:proxyCount]
			}
		}
	}
	return formatCPUList(proxyIDs), formatCPUList(benchIDs), benchIDs, nil
}

func pinSelfToCPUs(cpus []int) error {
	if len(cpus) == 0 {
		return nil
	}
	var mask unix.CPUSet
	mask.Zero()
	for _, id := range cpus {
		mask.Set(id)
	}
	entries, err := os.ReadDir("/proc/self/task")
	if err != nil {
		return unix.SchedSetaffinity(0, &mask)
	}
	var firstErr error
	for _, e := range entries {
		tid, err := strconv.Atoi(e.Name())
		if err != nil {
			continue
		}
		if err := unix.SchedSetaffinity(tid, &mask); err != nil && firstErr == nil {
			firstErr = err
		}
	}
	return firstErr
}

func fileSHA256(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func readLocalCommit(dir string) string {
	if b, err := os.ReadFile(filepath.Join(dir, ".baseline-commit")); err == nil {
		return strings.TrimSpace(string(b))
	}
	if _, err := os.Stat(filepath.Join(dir, ".git")); err == nil {
		if out, err := exec.Command("git", "-C", dir, "rev-parse", "HEAD").Output(); err == nil {
			return strings.TrimSpace(string(out))
		}
	}
	return ""
}

func verifyTargetBaseline(repoRoot, target, binPath string, verify bool) (string, string, error) {
	binSHA, err := fileSHA256(binPath)
	if err != nil {
		return "", "", fmt.Errorf("target binary %s not accessible: %w", binPath, err)
	}
	if target == "endgate-rattle" {
		return readLocalCommit(repoRoot), binSHA, nil
	}
	manifestPath := filepath.Join(repoRoot, "benchmark", "baselines", "manifest.json")
	data, err := os.ReadFile(manifestPath)
	if err != nil {
		if !verify {
			return "", binSHA, nil
		}
		return "", binSHA, fmt.Errorf("read %s: %w", manifestPath, err)
	}
	var manifest BaselinesManifest
	if err := json.Unmarshal(data, &manifest); err != nil {
		return "", binSHA, fmt.Errorf("parse %s: %w", manifestPath, err)
	}
	spec, ok := manifest.Targets[target]
	if !ok {
		return "", binSHA, nil
	}
	if spec.Patch != "" && spec.PatchSHA256 != "" {
		patchPath := filepath.Join(repoRoot, spec.Patch)
		gotPatchSHA, err := fileSHA256(patchPath)
		if err != nil {
			return "", binSHA, fmt.Errorf("read baseline patch %s: %w", patchPath, err)
		}
		if verify && gotPatchSHA != spec.PatchSHA256 {
			return "", binSHA, fmt.Errorf("%s patch sha256 mismatch: expected %s got %s", target, spec.PatchSHA256, gotPatchSHA)
		}
	}
	gotCommit := readLocalCommit(filepath.Join(repoRoot, spec.Workdir))
	if verify && spec.Commit != "" && gotCommit != spec.Commit {
		return gotCommit, binSHA, fmt.Errorf("%s baseline commit mismatch: expected %s got %q (run: bazel run //benchmark:prepare_baselines)", target, spec.Commit, gotCommit)
	}
	return gotCommit, binSHA, nil
}


func getClkTck() float64 {
	out, err := exec.Command("getconf", "CLK_TCK").Output()
	if err != nil {
		return 100.0
	}
	v, err := strconv.ParseFloat(strings.TrimSpace(string(out)), 64)
	if err != nil || v <= 0 {
		return 100.0
	}
	return v
}

func readProcCPU(pid int, tck float64) float64 {
	b, err := os.ReadFile(fmt.Sprintf("/proc/%d/stat", pid))
	if err != nil {
		return 0
	}
	s := string(b)
	idx := strings.LastIndexByte(s, ')')
	if idx < 0 || idx+2 >= len(s) {
		return 0
	}
	fields := strings.Fields(s[idx+2:])
	if len(fields) < 13 {
		return 0
	}
	utime, _ := strconv.ParseUint(fields[11], 10, 64)
	stime, _ := strconv.ParseUint(fields[12], 10, 64)
	return float64(utime+stime) / tck
}

func parseStatusVal(line, prefix string) (uint64, bool) {
	if !strings.HasPrefix(line, prefix) {
		return 0, false
	}
	fields := strings.Fields(strings.TrimPrefix(line, prefix))
	if len(fields) == 0 {
		return 0, false
	}
	v, err := strconv.ParseUint(fields[0], 10, 64)
	if err != nil {
		return 0, false
	}
	return v, true
}

func readProcStatus(pid int) ProcStatus {
	var out ProcStatus
	if b, err := os.ReadFile(fmt.Sprintf("/proc/%d/status", pid)); err == nil {
		for _, line := range strings.Split(string(b), "\n") {
			if v, ok := parseStatusVal(line, "VmHWM:"); ok {
				out.VmHWMKiB = v
			} else if v, ok := parseStatusVal(line, "VmRSS:"); ok {
				out.VmRSSKiB = v
			}
		}
	}
	if entries, err := os.ReadDir(fmt.Sprintf("/proc/%d/task", pid)); err == nil {
		for _, e := range entries {
			if b, err := os.ReadFile(fmt.Sprintf("/proc/%d/task/%s/status", pid, e.Name())); err == nil {
				for _, line := range strings.Split(string(b), "\n") {
					if v, ok := parseStatusVal(line, "voluntary_ctxt_switches:"); ok {
						out.VolCtxt += v
					} else if v, ok := parseStatusVal(line, "nonvoluntary_ctxt_switches:"); ok {
						out.NonVolCtxt += v
					}
				}
			}
		}
	}
	return out
}

type WindowSampler struct {
	pid       int
	tck       float64
	startTime time.Time
	startCPU  float64
	startSt   ProcStatus
	stopCh    chan struct{}
	doneCh    chan [2]float64
}

func startSampler(pid int, tck float64) *WindowSampler {
	ws := &WindowSampler{
		pid:       pid,
		tck:       tck,
		startTime: time.Now(),
		startCPU:  readProcCPU(pid, tck),
		startSt:   readProcStatus(pid),
		stopCh:    make(chan struct{}),
		doneCh:    make(chan [2]float64, 1),
	}
	go func() {
		var sum float64
		var count int
		var peak uint64
		sample := func() {
			st := readProcStatus(pid)
			if st.VmRSSKiB > 0 {
				sum += float64(st.VmRSSKiB)
				count++
				if st.VmRSSKiB > peak {
					peak = st.VmRSSKiB
				}
			}
		}
		sample()
		ticker := time.NewTicker(100 * time.Millisecond)
		defer ticker.Stop()
		for {
			select {
			case <-ws.stopCh:
				sample()
				mean := 0.0
				if count > 0 {
					mean = (sum / float64(count)) / 1024.0
				}
				ws.doneCh <- [2]float64{mean, float64(peak) / 1024.0}
				return
			case <-ticker.C:
				sample()
			}
		}
	}()
	return ws
}

func (ws *WindowSampler) Finish() RoundStats {
	wallMS := float64(time.Since(ws.startTime).Microseconds()) / 1000.0
	endCPU := readProcCPU(ws.pid, ws.tck)
	endSt := readProcStatus(ws.pid)
	close(ws.stopCh)
	res := <-ws.doneCh
	cpu := endCPU - ws.startCPU
	if cpu < 0 {
		cpu = 0
	}
	var vol, nonvol uint64
	if endSt.VolCtxt >= ws.startSt.VolCtxt {
		vol = endSt.VolCtxt - ws.startSt.VolCtxt
	}
	if endSt.NonVolCtxt >= ws.startSt.NonVolCtxt {
		nonvol = endSt.NonVolCtxt - ws.startSt.NonVolCtxt
	}
	return RoundStats{
		WallMS:           wallMS,
		CPUSec:           cpu,
		MeanRSSMiB:       res[0],
		WindowPeakRSSMiB: res[1],
		VmHWMMiB:         float64(endSt.VmHWMKiB) / 1024.0,
		VolCtxt:          vol,
		NonVolCtxt:       nonvol,
	}
}

func medianF64(vals []float64) float64 {
	if len(vals) == 0 {
		return 0
	}
	cp := slices.Clone(vals)
	slices.Sort(cp)
	return cp[len(cp)/2]
}

func summarizeLatency(samples []uint64) LatencyStats {
	if len(samples) == 0 {
		return LatencyStats{}
	}
	cp := slices.Clone(samples)
	slices.Sort(cp)
	n := len(cp)
	pct := func(p float64) uint64 {
		idx := int(p*float64(n)+0.999999) - 1
		if idx < 0 {
			idx = 0
		}
		if idx >= n {
			idx = n - 1
		}
		return cp[idx]
	}
	return LatencyStats{
		Samples: n,
		P50US:   pct(0.50),
		P95US:   pct(0.95),
		P99US:   pct(0.99),
		P999US:  pct(0.999),
		MaxUS:   cp[n-1],
	}
}


func medianU64(vals []uint64) uint64 {
	if len(vals) == 0 {
		return 0
	}
	cp := slices.Clone(vals)
	slices.Sort(cp)
	return cp[len(cp)/2]
}

func medianLatencyStats(stats []LatencyStats) LatencyStats {
	valid := make([]LatencyStats, 0, len(stats))
	totalSamples := 0
	for _, s := range stats {
		if s.Samples > 0 {
			valid = append(valid, s)
			totalSamples += s.Samples
		}
	}
	if len(valid) == 0 {
		return LatencyStats{}
	}
	p50s := make([]uint64, len(valid))
	p95s := make([]uint64, len(valid))
	p99s := make([]uint64, len(valid))
	p999s := make([]uint64, len(valid))
	maxs := make([]uint64, len(valid))
	for i, s := range valid {
		p50s[i] = s.P50US
		p95s[i] = s.P95US
		p99s[i] = s.P99US
		p999s[i] = s.P999US
		maxs[i] = s.MaxUS
	}
	return LatencyStats{
		Samples: totalSamples,
		P50US:   medianU64(p50s),
		P95US:   medianU64(p95s),
		P99US:   medianU64(p99s),
		P999US:  medianU64(p999s),
		MaxUS:   medianU64(maxs),
	}
}

func countProcFDs(pid int) int {
	entries, err := os.ReadDir(fmt.Sprintf("/proc/%d/fd", pid))
	if err != nil {
		return -1
	}
	return len(entries)
}

