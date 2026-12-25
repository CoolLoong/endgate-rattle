package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"runtime/debug"
	"strconv"
	"strings"
	"time"

	"github.com/sandertv/gophertunnel/minecraft/protocol"
	"github.com/sandertv/gophertunnel/minecraft/protocol/packet"
)

const (
	firstXUID       uint64 = 2535400000000000
	lobbyRuntimeID  uint64 = 7
	hubRuntimeID    uint64 = 11
	measureRounds          = 3
	roundTicks             = 80
	chunkPayloadLen        = 32 * 1024
)

type ProtoAdapter struct {
	ProtocolID  int32
	GameVersion string
	ClientPool  func() packet.Pool
	ServerPool  func() packet.Pool
}

var registeredProtocols = map[int32]ProtoAdapter{
	protocol.CurrentProtocol: {
		ProtocolID:  protocol.CurrentProtocol,
		GameVersion: protocol.CurrentVersion,
		ClientPool:  packet.NewClientPool,
		ServerPool:  packet.NewServerPool,
	},
}

type BenchConfig struct {
	Target           string
	Protocol         int32
	Adapter          ProtoAdapter
	Tiers            []int
	OutPath          string
	ProxyCPUs        string
	EndgateRattleBin string
	EndgateCppBin    string
	WaterdogJar      string
	JavaBin          string
	BeaconBin        string
	ClkTck           float64
	ContinueOnFail   bool
}

func (c *BenchConfig) isJVM() bool {
	return c.Target == "waterdogpe"
}

func (c *BenchConfig) warmupRounds() int {
	if c.isJVM() {
		return 2
	}
	return 1
}

func (c *BenchConfig) warmupTicks() int {
	if c.isJVM() {
		return 40
	}
	return 30
}

func (c *BenchConfig) jvmSettle() {
	if c.isJVM() {
		time.Sleep(500 * time.Millisecond)
	}
}

func logTierDone(cfg *BenchConfig, rep ScenarioReport) {
	if rep.Status == "ok" {
		p99 := uint64(0)
		if rep.Latency != nil {
			p99 = rep.Latency.P99US
		}
		cpuUtil := 0.0
		swP50 := uint64(0)
		if rep.Extra != nil {
			if v, ok := rep.Extra["cpu_util"].(float64); ok {
				cpuUtil = v
			}
			if sl, ok := rep.Extra["switch_latency"].(LatencyStats); ok {
				swP50 = sl.P50US
			}
		}
		fmt.Fprintf(os.Stderr, "[%s] %s OK: rtt_p99=%.2fms sw_p50=%.1fms cpu=%.2fc rss=%.1fMiB hwm=%.1fMiB\n",
			cfg.Target, rep.Scenario, float64(p99)/1000.0, float64(swP50)/1000.0, cpuUtil, rep.MedianMeanRSSMiB, rep.MaxVmHWMMiB)
	} else {
		fmt.Fprintf(os.Stderr, "[%s] %s %s: %s\n", cfg.Target, rep.Scenario, strings.ToUpper(rep.Status), rep.Error)
	}
}

func parseTiers(raw string) ([]int, error) {
	var out []int
	for _, part := range strings.Split(raw, ",") {
		part = strings.TrimSpace(part)
		if part == "" {
			continue
		}
		n, err := strconv.Atoi(part)
		if err != nil || n < 10 {
			return nil, fmt.Errorf("invalid tier %q (must be integer >= 10)", part)
		}
		out = append(out, n)
	}
	if len(out) == 0 {
		return []int{10, 50, 100, 200, 500, 1000}, nil
	}
	return out, nil
}

func detectRepoRoot() string {
	if wd, err := os.Getwd(); err == nil {
		dir := wd
		for {
			if _, err := os.Stat(filepath.Join(dir, "MODULE.bazel")); err == nil {
				return dir
			}
			parent := filepath.Dir(dir)
			if parent == dir {
				break
			}
			dir = parent
		}
	}
	return "."
}

func detectJavaBin() string {
	if p, err := exec.LookPath("java"); err == nil {
		return p
	}
	return "/usr/lib/jvm/java-21-openjdk/bin/java"
}

func main() {
	if runtime.GOOS != "linux" || runtime.GOARCH != "amd64" {
		fmt.Fprintf(os.Stderr, "benchmark only supports linux/amd64 (got %s/%s)\n", runtime.GOOS, runtime.GOARCH)
		os.Exit(2)
	}
	debug.SetGCPercent(400)
	repoRoot := detectRepoRoot()
	target := flag.String("target", "endgate-rattle", "endgate-rattle | endgate-cpp | waterdogpe | beacon-proxy")
	protoNum := flag.Int("protocol", int(protocol.CurrentProtocol), "Bedrock protocol version")
	tiersRaw := flag.String("tiers", "10,50,100,200,500,1000", "comma-separated concurrent player tiers")
	continueOnFail := flag.Bool("continue-on-fail", false, "continue higher player tiers after a tier failure")
	outPath := flag.String("out", "", "output json file path")
	proxyCPUsFlag := flag.String("proxy-cpus", "auto", "proxy CPU list, auto, or none")
	benchCPUsFlag := flag.String("bench-cpus", "auto", "benchmarker CPU list, auto, or none")
	verifyBaseline := flag.Bool("verify-baseline", true, "verify target matches benchmark/baselines/manifest.json")
	endgateBin := flag.String("endgate-rattle", filepath.Join(repoRoot, "target/bazel-bin/crates/endgate_bin/endgate.o3"), "endgate-rattle binary")
	endgateCppBin := flag.String("endgate-cpp", filepath.Join(repoRoot, ".tools/endgate-cpp/build/Release/endgate"), "endgate-cpp binary")
	wdJar := flag.String("waterdog-jar", filepath.Join(repoRoot, ".tools/waterdogpe/build/libs/Waterdog.jar"), "WaterdogPE jar")
	javaBin := flag.String("java", detectJavaBin(), "java binary")
	beaconBin := flag.String("beacon-proxy", filepath.Join(repoRoot, ".tools/beacon-proxy/beacon"), "beacon-proxy binary")
	flag.Parse()

	adapter, ok := registeredProtocols[int32(*protoNum)]
	if !ok {
		fmt.Fprintf(os.Stderr, "unsupported protocol %d\n", *protoNum)
		os.Exit(2)
	}
	tiers, err := parseTiers(*tiersRaw)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%v\n", err)
		os.Exit(2)
	}

	availCPUs := detectAvailableCPUs()
	proxyCPUs, benchCPUs, benchIDs, err := planCPUPartition(availCPUs, *proxyCPUsFlag, *benchCPUsFlag)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%v\n", err)
		os.Exit(2)
	}
	if err := pinSelfToCPUs(benchIDs); err != nil {
		fmt.Fprintf(os.Stderr, "warning: pin benchmarker cpus (%s): %v\n", benchCPUs, err)
	}

	var targetBin string
	switch *target {
	case "endgate-rattle":
		targetBin = *endgateBin
	case "endgate-cpp":
		targetBin = *endgateCppBin
	case "waterdogpe":
		targetBin = *wdJar
	case "beacon-proxy":
		targetBin = *beaconBin
	default:
		fmt.Fprintf(os.Stderr, "unknown target %q\n", *target)
		os.Exit(2)
	}
	baselineCommit, binarySHA, err := verifyTargetBaseline(repoRoot, *target, targetBin, *verifyBaseline)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%v\n", err)
		os.Exit(2)
	}
	fmt.Fprintf(os.Stderr, "[bench] linux/amd64 cpus=%d (%s) proxy=%s bench=%s target=%s commit=%s sha256=%.12s\n",
		len(availCPUs), formatCPUList(availCPUs), proxyCPUs, benchCPUs, *target, baselineCommit, binarySHA)

	cfg := &BenchConfig{
		Target:           *target,
		Protocol:         int32(*protoNum),
		Adapter:          adapter,
		Tiers:            tiers,
		OutPath:          *outPath,
		ProxyCPUs:        proxyCPUs,
		EndgateRattleBin: *endgateBin,
		EndgateCppBin:    *endgateCppBin,
		WaterdogJar:      *wdJar,
		JavaBin:          *javaBin,
		BeaconBin:        *beaconBin,
		ClkTck:           getClkTck(),
		ContinueOnFail:   *continueOnFail,
	}

	tStart := time.Now()
	reports := runWorkloadRamp(cfg)

	full := FullReport{
		Platform:       runtime.GOOS + "/" + runtime.GOARCH,
		HostCPUs:       len(availCPUs),
		AvailCPUs:      formatCPUList(availCPUs),
		Target:         cfg.Target,
		BaselineCommit: baselineCommit,
		BinarySHA256:   binarySHA,
		Protocol:       cfg.Protocol,
		GameVersion:    cfg.Adapter.GameVersion,
		ProxyCPUs:      cfg.ProxyCPUs,
		BenchCPUs:      benchCPUs,
		TotalWallSec:   time.Since(tStart).Seconds(),
		Scenarios:      reports,
	}
	b, _ := json.MarshalIndent(full, "", "  ")
	if cfg.OutPath != "" {
		if err := os.WriteFile(cfg.OutPath, b, 0644); err != nil {
			fmt.Fprintf(os.Stderr, "write out: %v\n", err)
			os.Exit(1)
		}
	} else {
		fmt.Println(string(b))
	}
}
