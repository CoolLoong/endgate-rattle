package main

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

type ProxyProc struct {
	cmd     *exec.Cmd
	pid     int
	addr    string
	workdir string
	logsMu  sync.Mutex
	logs    []string
}

func execPinned(proxyCPUs string, name string, args ...string) *exec.Cmd {
	if proxyCPUs != "" {
		full := append([]string{"-c", proxyCPUs, name}, args...)
		return exec.Command("taskset", full...)
	}
	return exec.Command(name, args...)
}

func startProxy(cfg *BenchConfig, servers [][2]string, tag string) (*ProxyProc, error) {
	port, err := freePort()
	if err != nil {
		return nil, err
	}
	workdir, err := os.MkdirTemp("", fmt.Sprintf("bench2259-%s-%s-", cfg.Target, tag))
	if err != nil {
		return nil, err
	}
	addr := fmt.Sprintf("127.0.0.1:%d", port)
	var cmd *exec.Cmd
	var readyNeedle string

	switch cfg.Target {
	case "endgate-rattle":
		var srvBuf strings.Builder
		for _, s := range servers {
			fmt.Fprintf(&srvBuf, "%s = \"%s\"\n", s[0], s[1])
		}
		toml := fmt.Sprintf(
			"bind = \"%s\"\nonline-mode = false\nshow-max-players = 2000\n\n[packet-limiter]\ninterval = 7\npackets-per-second = -1\nbytes-per-second = -1\ndecompressed-bytes-per-second = -1\n\n[servers]\n%stry = [\"%s\"]\n\n[advanced]\nlogin-ratelimit = 0\nconnection-timeout = 15000\nread-timeout = 60000\ncommand-rate-limit = 0\nlog-player-connections = false\n",
			addr, srvBuf.String(), servers[0][0],
		)
		if err := os.WriteFile(filepath.Join(workdir, "endgate.toml"), []byte(toml), 0644); err != nil {
			os.RemoveAll(workdir)
			return nil, err
		}
		cmd = execPinned(cfg.ProxyCPUs, cfg.EndgateRattleBin)
		readyNeedle = "Listening on"
	case "endgate-cpp":
		var srvBuf strings.Builder
		for _, s := range servers {
			fmt.Fprintf(&srvBuf, "%s = \"nethernet://%s\"\n", s[0], s[1])
		}
		toml := fmt.Sprintf(
			"config-version = \"1.0\"\nbind = \"%s\"\nonline-mode = false\nshow-max-players = 2000\nplayer-info-forwarding-mode = \"none\"\nenable-player-address-logging = false\n\n[servers]\n%stry = [\"%s\"]\n\n[advanced]\ncompression-threshold = 256\ncompression-level = -1\nlogin-ratelimit = 0\nconnection-timeout = 15000\nread-timeout = 60000\ncommand-rate-limit = 0\nlog-player-connections = false\n\n[metrics]\nenabled = false\n",
			addr, srvBuf.String(), servers[0][0],
		)
		if err := os.WriteFile(filepath.Join(workdir, "endgate.toml"), []byte(toml), 0644); err != nil {
			os.RemoveAll(workdir)
			return nil, err
		}
		cmd = execPinned(cfg.ProxyCPUs, cfg.EndgateCppBin)
		readyNeedle = "Done ("
	case "waterdogpe":
		var srvBuf strings.Builder
		for _, s := range servers {
			fmt.Fprintf(&srvBuf, "  %s:\n    address: %s\n    server_type: nethernet\n", s[0], s[1])
		}
		yml := fmt.Sprintf(
			"listener:\n  host: %s\n  transport: nethernet\n  max_players: 2000\n  priorities:\n  - %s\nservers:\n%snetwork_settings:\n  connection_throttle: -1\n  login_throttle: -1\n  error_timeout: 0\n  proxy_protocol_whitelisted_ips:\n  - 127.0.0.1\nnethernet:\n  signaling:\n    mode: builtin\n    stun_discovery: false\n    advertise_addresses:\n    - 127.0.0.1\nonline_mode: false\nuse_fast_transfer: true\npermissions_default:\n- waterdog.player.transfer\n- waterdog.command.server.permission\nenable_query: false\nenable_statistics: false\nenable_error_reporting: false\nconfig_version: 3\n",
			addr, servers[0][0], srvBuf.String(),
		)
		if err := os.WriteFile(filepath.Join(workdir, "config.yml"), []byte(yml), 0644); err != nil {
			os.RemoveAll(workdir)
			return nil, err
		}
		cmd = execPinned(cfg.ProxyCPUs, cfg.JavaBin, "-jar", cfg.WaterdogJar)
		readyNeedle = "NetherNet signaling listening on"
	case "beacon-proxy":
		ctrlPort, err := freePort()
		if err != nil {
			os.RemoveAll(workdir)
			return nil, err
		}
		var srvBuf strings.Builder
		for _, s := range servers {
			fmt.Fprintf(&srvBuf, "%s = { address = \"%s\", transport = \"nethernet\", forwarding = \"endstone\", resource-packs = false }\n", s[0], s[1])
		}
		toml := fmt.Sprintf(
			"config-version = \"1.0\"\nmode = \"relay\"\nbind = \"%s\"\nmotd = \"BeaconBench\"\nmax-players = 0\nshow-max-players = 2000\n\n[servers]\n%stry = [\"%s\"]\n\n[advanced]\ncontrol-port = %d\nlogin-ratelimit = 0\npackets-per-second = 0\nsessions-per-ip = 0\ncompression = \"flate\"\ncompression-threshold = 256\nnethernet-udp-port = %d\nnethernet-ipv6 = false\nnethernet-encryption = false\nlibrary-logins = \"off\"\nworld-join-nonce = false\nseamless-switches = true\n",
			addr, srvBuf.String(), servers[0][0], ctrlPort, port,
		)
		if err := os.WriteFile(filepath.Join(workdir, "beacon.toml"), []byte(toml), 0644); err != nil {
			os.RemoveAll(workdir)
			return nil, err
		}
		if err := os.WriteFile(filepath.Join(workdir, "forwarding.secret"), []byte("bench-secret-0123456789"), 0600); err != nil {
			os.RemoveAll(workdir)
			return nil, err
		}
		cmd = execPinned(cfg.ProxyCPUs, cfg.BeaconBin)
		cmd.Env = append(os.Environ(), "BEACON_LOCAL_ONLY=1", "BEACON_BENCH_OFFLINE=1")
		readyNeedle = "running - type help for commands"
	default:
		os.RemoveAll(workdir)
		return nil, fmt.Errorf("unknown target: %s", cfg.Target)
	}

	cmd.Dir = workdir
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		os.RemoveAll(workdir)
		return nil, err
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		os.RemoveAll(workdir)
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		os.RemoveAll(workdir)
		return nil, err
	}

	pp := &ProxyProc{
		cmd:     cmd,
		pid:     cmd.Process.Pid,
		addr:    addr,
		workdir: workdir,
	}
	readyCh := make(chan struct{}, 1)
	var readyOnce sync.Once
	consume := func(r io.Reader, prefix string) {
		sc := bufio.NewScanner(r)
		sc.Buffer(make([]byte, 64*1024), 1024*1024)
		for sc.Scan() {
			line := sc.Text()
			pp.logsMu.Lock()
			if len(pp.logs) < 300 {
				pp.logs = append(pp.logs, prefix+line)
			}
			pp.logsMu.Unlock()
			if strings.Contains(line, readyNeedle) {
				readyOnce.Do(func() { readyCh <- struct{}{} })
			}
		}
	}
	go consume(stdout, "")
	go consume(stderr, "[stderr] ")

	select {
	case <-readyCh:
		time.Sleep(150 * time.Millisecond)
		return pp, nil
	case <-time.After(60 * time.Second):
		pp.Stop()
		return nil, fmt.Errorf("%s start timeout:\n%s", cfg.Target, pp.LogsTail(40))
	}
}

func (pp *ProxyProc) LogsTail(n int) string {
	pp.logsMu.Lock()
	defer pp.logsMu.Unlock()
	start := len(pp.logs) - n
	if start < 0 {
		start = 0
	}
	return strings.Join(pp.logs[start:], "\n")
}

func (pp *ProxyProc) Stop() {
	if pp.cmd != nil && pp.cmd.Process != nil {
		_ = pp.cmd.Process.Kill()
		_ = pp.cmd.Wait()
	}
	_ = os.RemoveAll(pp.workdir)
}

