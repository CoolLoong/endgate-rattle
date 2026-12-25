package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/df-mc/go-nethernet"
	"github.com/df-mc/go-nethernet/endpoint"
	"github.com/go-gl/mathgl/mgl32"
	"github.com/sandertv/gophertunnel/minecraft/protocol/packet"
)

func makeCompressiblePayload(size int) string {
	const pattern = "CHUNK_SECTION_PALETTE_V9_AIR_STONE_DIRT_GRASS_WATER_OAK_LOG_LEAVES_0123456789ABCDEF|"
	var b strings.Builder
	b.Grow(size)
	var state uint64 = 0x9e3779b97f4a7c15
	for b.Len() < size {
		if (b.Len()/256)%4 == 3 {
			state = state*6364136223846793005 + 1442695040888963407
			b.WriteByte(byte('!' + (state>>33)%90))
		} else {
			rem := size - b.Len()
			if rem >= len(pattern) {
				b.WriteString(pattern)
			} else {
				b.WriteString(pattern[:rem])
			}
		}
	}
	return b.String()
}

func runPrimeBurst(clients []*BenchClient, pktsPerPlayer int) error {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	var errMu sync.Mutex
	var firstErr error
	recordErr := func(err error) {
		errMu.Lock()
		if firstErr == nil {
			firstErr = err
		}
		errMu.Unlock()
		cancel()
	}
	var wg sync.WaitGroup
	for i, c := range clients {
		wg.Add(1)
		go func(idx int, bc *BenchClient) {
			defer wg.Done()
			const inFlight = 4
			sent, got := 0, 0
			prefix := fmt.Sprintf("PR:%d:", idx)
			for got < pktsPerPlayer {
				for sent < pktsPerPlayer && sent-got < inFlight && ctx.Err() == nil {
					if err := bc.write(&packet.Text{TextType: packet.TextTypeRaw, Message: fmt.Sprintf("%s%d", prefix, sent)}); err != nil {
						recordErr(fmt.Errorf("%s prime send: %w", bc.name, err))
						return
					}
					sent++
				}
				select {
				case pk := <-bc.pktCh:
					if tp, ok := pk.(*packet.Text); ok && strings.HasPrefix(tp.Message, prefix) {
						got++
					}
				case err := <-bc.errCh:
					recordErr(fmt.Errorf("%s prime recv: %w", bc.name, err))
					return
				case <-ctx.Done():
					recordErr(fmt.Errorf("%s prime timeout (%d/%d)", bc.name, got, pktsPerPlayer))
					return
				}
			}
		}(i, c)
	}
	wg.Wait()
	return firstErr
}

func runActiveWindow(clients []*BenchClient, hub *MockBackend, ticks int, motionRaw, chunkRaw []byte) ([]uint64, int, int64, int64, string) {
	n := len(clients)
	allLats := make([][]uint64, n)
	var errCount atomic.Int64
	var rewriteCount atomic.Int64
	var chunkCount atomic.Int64
	var firstErrMu sync.Mutex
	var firstErr string
	recordErr := func(msg string) {
		errCount.Add(1)
		firstErrMu.Lock()
		if firstErr == "" {
			firstErr = msg
		}
		firstErrMu.Unlock()
	}
	var wg sync.WaitGroup
	for i, c := range clients {
		wg.Add(1)
		go func(idx int, bc *BenchClient) {
			defer wg.Done()
			lats := make([]uint64, 0, ticks)
			time.Sleep(time.Duration((idx*37)%50) * time.Millisecond)
			ticker := time.NewTicker(50 * time.Millisecond)
			defer ticker.Stop()
			for f := 0; f < ticks; f++ {
				if f > 0 {
					<-ticker.C
				}
				tag := fmt.Sprintf("WK:%d:%d", idx, f)
				t0 := time.Now()
				if err := bc.write(&packet.Text{TextType: packet.TextTypeChat, SourceName: bc.name, Message: tag}); err != nil {
					recordErr(fmt.Sprintf("%s write: %v", bc.name, err))
					return
				}
				_ = hub.SendRaw(bc.name, motionRaw)
				if f%20 == idx%20 {
					_ = hub.SendRaw(bc.name, chunkRaw)
				}
				deadline := time.NewTimer(5 * time.Second)
				gotEcho := false
				for !gotEcho {
					select {
					case pk := <-bc.pktCh:
						switch p := pk.(type) {
						case *packet.Text:
							if p.Message == tag {
								lats = append(lats, uint64(time.Since(t0).Microseconds()))
								gotEcho = true
							} else if strings.HasPrefix(p.Message, "CHK:") {
								chunkCount.Add(1)
							}
						case *packet.SetActorMotion:
							if p.EntityRuntimeID != bc.clientRID {
								recordErr(fmt.Sprintf("%s bad rewrite id %d != %d", bc.name, p.EntityRuntimeID, bc.clientRID))
								deadline.Stop()
								return
							}
							rewriteCount.Add(1)
						}
					case err := <-bc.errCh:
						recordErr(fmt.Sprintf("%s recv: %v", bc.name, err))
						deadline.Stop()
						return
					case <-deadline.C:
						recordErr(fmt.Sprintf("%s echo timeout", bc.name))
						return
					}
				}
				deadline.Stop()
			}
			allLats[idx] = lats
		}(i, c)
	}
	wg.Wait()
	var flat []uint64
	for _, l := range allLats {
		flat = append(flat, l...)
	}
	return flat, int(errCount.Load()), rewriteCount.Load(), chunkCount.Load(), firstErr
}

func fireFaultPair(proxyAddr string) {
	c := &http.Client{Timeout: 2 * time.Second}
	resp, err := c.Post("http://"+proxyAddr+"/v1/join", "application/json", strings.NewReader("{bad-json"))
	if err == nil {
		_, _ = io.ReadAll(resp.Body)
		resp.Body.Close()
	}

	key, err := ecdsa.GenerateKey(elliptic.P384(), rand.Reader)
	if err != nil {
		return
	}
	id, err := nethernet.SelfSignedIdentity(key, "self")
	if err != nil {
		return
	}
	log := discardLogger()
	sig := endpoint.ClientConfig{
		Logger: log,
		HTTPClient: &http.Client{
			Timeout:   2 * time.Second,
			Transport: &http.Transport{DisableKeepAlives: true},
		},
	}.New()
	dialer := nethernet.Dialer{
		Identity:          id,
		Log:               log,
		API:               sharedLoopbackAPI(),
		DisableTrickleICE: true,
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Millisecond)
	conn, err := dialer.DialContext(ctx, "http://"+proxyAddr, sig)
	cancel()
	if err == nil && conn != nil {
		_ = conn.Close()
	}
}

func tierRoleCounts(nPlayers int) (nActive, nSwitchers, nChurn, nSlow int) {
	nSwitchers = nPlayers / 10
	if nSwitchers < 1 {
		nSwitchers = 1
	}
	nChurn = nPlayers / 10
	if nChurn < 1 {
		nChurn = 1
	}
	if nPlayers >= 50 {
		nSlow = nPlayers / 50
		if nSlow < 1 {
			nSlow = 1
		}
	}
	nActive = nPlayers - nSwitchers - nChurn - nSlow
	if nActive < 1 {
		nActive = 1
	}
	return nActive, nSwitchers, nChurn, nSlow
}

func runWorkloadRamp(cfg *BenchConfig) []ScenarioReport {
	reports := make([]ScenarioReport, 0, len(cfg.Tiers))
	failAllFrom := func(startIdx int, err error, pp *ProxyProc) []ScenarioReport {
		for i := startIdx; i < len(cfg.Tiers); i++ {
			n := cfg.Tiers[i]
			status := "failed"
			msg := err.Error()
			if i > startIdx {
				status = "skipped"
				msg = "previous tier failed"
			}
			rep := ScenarioReport{
				Scenario: fmt.Sprintf("players_%d", n),
				Target:   cfg.Target,
				Protocol: cfg.Protocol,
				Status:   status,
				Error:    msg,
				Players:  n,
			}
			if i == startIdx && pp != nil {
				rep.Extra = map[string]any{"logs_tail": pp.LogsTail(40)}
			}
			logTierDone(cfg, rep)
			reports = append(reports, rep)
		}
		return reports
	}

	lobby, err := startMockBackend("lobby", lobbyRuntimeID, cfg.Adapter)
	if err != nil {
		return failAllFrom(0, err, nil)
	}
	defer lobby.Close()
	hub, err := startMockBackend("hub", hubRuntimeID, cfg.Adapter)
	if err != nil {
		return failAllFrom(0, err, nil)
	}
	defer hub.Close()
	pp, err := startProxy(cfg, [][2]string{{"lobby", lobby.addr}, {"hub", hub.addr}}, "ramp")
	if err != nil {
		return failAllFrom(0, err, nil)
	}
	defer pp.Stop()

	baseRSSKiB := readProcStatus(pp.pid).VmRSSKiB
	motionRaw := encodePacket(&packet.SetActorMotion{
		EntityRuntimeID: hubRuntimeID,
		Velocity:        mgl32.Vec3{0.1, 0.2, 0.3},
	})
	chunkRaw := encodePacket(&packet.Text{
		TextType: packet.TextTypeRaw,
		Message:  "CHK:" + makeCompressiblePayload(chunkPayloadLen-4),
	})
	slowChunkRaw := encodePacket(&packet.Text{
		TextType: packet.TextTypeRaw,
		Message:  "SLW:" + makePayloadString(chunkPayloadLen-4),
	})

	var active []*BenchClient
	var switchers []*BenchClient
	var switcherOnLobby []bool
	var slow []*BenchClient
	defer func() {
		for _, c := range active {
			c.Close()
		}
		for _, c := range switchers {
			c.Close()
		}
		for _, c := range slow {
			c.Close()
		}
	}()

	nextPlayerID := 0
	var churnSeq atomic.Uint64
	firstSwitchDone := false
	primed := false
	failedPrev := false

	for tIdx, nPlayers := range cfg.Tiers {
		name := fmt.Sprintf("players_%d", nPlayers)
		if failedPrev && !cfg.ContinueOnFail {
			rep := ScenarioReport{
				Scenario: name,
				Target:   cfg.Target,
				Protocol: cfg.Protocol,
				Status:   "skipped",
				Error:    "previous tier failed",
				Players:  nPlayers,
			}
			logTierDone(cfg, rep)
			reports = append(reports, rep)
			continue
		}
		fmt.Fprintf(os.Stderr, "[%s p=%d] running %s...\n", cfg.Target, cfg.Protocol, name)

		nActive, nSwitchers, nChurn, nSlow := tierRoleCounts(nPlayers)
		tierFail := func(err error) ScenarioReport {
			rep := ScenarioReport{
				Scenario: name,
				Target:   cfg.Target,
				Protocol: cfg.Protocol,
				Status:   "failed",
				Error:    err.Error(),
				Players:  nPlayers,
				Extra:    map[string]any{"logs_tail": pp.LogsTail(40)},
			}
			logTierDone(cfg, rep)
			failedPrev = true
			return rep
		}

		if nActive < len(active) {
			for i := nActive; i < len(active); i++ {
				active[i].Close()
			}
			active = active[:nActive]
		} else if nActive > len(active) {
			need := nActive - len(active)
			added, err := joinNewPlayers(pp.addr, lobby, nextPlayerID, need, cfg.Adapter)
			if err != nil {
				reports = append(reports, tierFail(fmt.Errorf("join active (+%d): %w", need, err)))
				continue
			}
			nextPlayerID += need
			if err := switchPlayersBatched(added, hub, "hub", fmt.Sprintf("act%d", tIdx), 24, !firstSwitchDone); err != nil {
				for _, c := range added {
					c.Close()
				}
				reports = append(reports, tierFail(fmt.Errorf("switch active to hub: %w", err)))
				continue
			}
			firstSwitchDone = true
			active = append(active, added...)
		}

		if nSwitchers < len(switchers) {
			for i := nSwitchers; i < len(switchers); i++ {
				switchers[i].Close()
			}
			switchers = switchers[:nSwitchers]
			switcherOnLobby = switcherOnLobby[:nSwitchers]
		} else if nSwitchers > len(switchers) {
			need := nSwitchers - len(switchers)
			added, err := joinNewPlayers(pp.addr, lobby, nextPlayerID, need, cfg.Adapter)
			if err != nil {
				reports = append(reports, tierFail(fmt.Errorf("join switchers (+%d): %w", need, err)))
				continue
			}
			nextPlayerID += need
			if !primed {
				if err := switchPlayersBatched(added, hub, "hub", fmt.Sprintf("swp1_%d", tIdx), 24, !firstSwitchDone); err != nil {
					for _, c := range added {
						c.Close()
					}
					reports = append(reports, tierFail(fmt.Errorf("switcher warmup1: %w", err)))
					continue
				}
				firstSwitchDone = true
				if err := switchPlayersBatched(added, lobby, "lobby", fmt.Sprintf("swp2_%d", tIdx), 24, false); err != nil {
					for _, c := range added {
						c.Close()
					}
					reports = append(reports, tierFail(fmt.Errorf("switcher warmup2: %w", err)))
					continue
				}
			}
			switchers = append(switchers, added...)
			for i := 0; i < need; i++ {
				switcherOnLobby = append(switcherOnLobby, true)
			}
		}

		if nSlow < len(slow) {
			for i := nSlow; i < len(slow); i++ {
				slow[i].Close()
			}
			slow = slow[:nSlow]
		} else if nSlow > len(slow) {
			need := nSlow - len(slow)
			added, err := joinNewPlayers(pp.addr, lobby, nextPlayerID, need, cfg.Adapter)
			if err != nil {
				reports = append(reports, tierFail(fmt.Errorf("join slow (+%d): %w", need, err)))
				continue
			}
			nextPlayerID += need
			if err := switchPlayersBatched(added, hub, "hub", fmt.Sprintf("slw%d", tIdx), 24, !firstSwitchDone); err != nil {
				for _, c := range added {
					c.Close()
				}
				reports = append(reports, tierFail(fmt.Errorf("switch slow to hub: %w", err)))
				continue
			}
			firstSwitchDone = true
			slow = append(slow, added...)
		}

		if !primed {
			primePerPlayer := (10000 + nActive - 1) / nActive
			if primePerPlayer < 20 {
				primePerPlayer = 20
			}
			if err := runPrimeBurst(active, primePerPlayer); err != nil {
				reports = append(reports, tierFail(fmt.Errorf("prime burst: %w", err)))
				continue
			}
			for w := 0; w < cfg.warmupRounds(); w++ {
				if _, wErrs, _, _, wMsg := runActiveWindow(active, hub, cfg.warmupTicks(), motionRaw, chunkRaw); wErrs > 0 {
					reports = append(reports, tierFail(fmt.Errorf("warmup round %d failed (%d errors: %s)", w, wErrs, wMsg)))
					goto nextTier
				}
			}
			cfg.jvmSettle()
			primed = true
		} else {
			if _, wErrs, _, _, wMsg := runActiveWindow(active, hub, 20, motionRaw, chunkRaw); wErrs > 0 {
				reports = append(reports, tierFail(fmt.Errorf("tier settle failed (%d errors: %s)", wErrs, wMsg)))
				continue
			}
		}

		{
			fdBefore := countProcFDs(pp.pid)
			fdPeak := fdBefore
			var fdPeakMu sync.Mutex
			updateFDPeak := func() {
				cur := countProcFDs(pp.pid)
				fdPeakMu.Lock()
				if cur > fdPeak {
					fdPeak = cur
				}
				fdPeakMu.Unlock()
			}

			rounds := make([]RoundStats, 0, measureRounds)
			roundRTTStats := make([]LatencyStats, 0, measureRounds)
			roundSwStats := make([]LatencyStats, 0, measureRounds)
			roundLgStats := make([]LatencyStats, 0, measureRounds)
			roundMtStats := make([]LatencyStats, 0, measureRounds)
			var totalDataErrs, totalSwitchErrs, totalLoginErrs, totalMotdErrs int
			var totalSwitches, totalLogins, totalRewrites, totalChunks, totalSlowDrops int64
			var firstFailDetail string
			var failDetailMu sync.Mutex
			recordFailDetail := func(msg string) {
				failDetailMu.Lock()
				if firstFailDetail == "" {
					firstFailDetail = msg
				}
				failDetailMu.Unlock()
			}

			for r := 0; r < measureRounds; r++ {
				stopNew := make(chan struct{})
				var bgWG sync.WaitGroup
				var swMu, lgMu, mtMu sync.Mutex
				var roundSwLats, roundLgLats, roundMtLats []uint64
				var swCount, swErrs, lgCount, lgErrs, mtErrs, slDrops atomic.Int64

				for sIdx, sClient := range switchers {
					bgWG.Add(1)
					go func(idx int, bc *BenchClient, roundIdx int) {
						defer bgWG.Done()
						stagger := time.Duration((idx*2000)/nSwitchers) * time.Millisecond
						if stagger > 0 {
							t := time.NewTimer(stagger)
							select {
							case <-stopNew:
								t.Stop()
								return
							case <-t.C:
							}
						}
						ticker := time.NewTicker(2 * time.Second)
						defer ticker.Stop()
						iter := 0
						for {
							select {
							case <-stopNew:
								return
							default:
							}
							var dst *MockBackend
							var dstName string
							if switcherOnLobby[idx] {
								dst = hub
								dstName = "hub"
							} else {
								dst = lobby
								dstName = "lobby"
							}
							tag := fmt.Sprintf("t%dr%ds%di%d", tIdx, roundIdx, idx, iter)
							iter++
							swCtx, cancelSw := context.WithTimeout(context.Background(), 10*time.Second)
							latUS, err := switchSinglePlayer(swCtx, bc, dst, dstName, tag)
							cancelSw()
							if err != nil {
								recordFailDetail("switch: " + err.Error())
								swErrs.Add(1)
								return
							}
							switcherOnLobby[idx] = !switcherOnLobby[idx]
							swCount.Add(1)
							swMu.Lock()
							roundSwLats = append(roundSwLats, latUS)
							swMu.Unlock()

							select {
							case <-stopNew:
								return
							case <-ticker.C:
							}
						}
					}(sIdx, sClient, r)
				}

				for cIdx := 0; cIdx < nChurn; cIdx++ {
					bgWG.Add(1)
					go func(slot int) {
						defer bgWG.Done()
						stagger := time.Duration((slot*2000)/nChurn) * time.Millisecond
						if stagger > 0 {
							t := time.NewTimer(stagger)
							select {
							case <-stopNew:
								t.Stop()
								return
							case <-t.C:
							}
						}
						for {
							select {
							case <-stopNew:
								return
							default:
							}
							id := churnSeq.Add(1)
							pname := fmt.Sprintf("Churn%d", id)
							joinBase := lobby.SnapshotJoinEpochs([]string{pname})
							lCtx, cancelL := context.WithTimeout(context.Background(), 10*time.Second)
							t0 := time.Now()
							bc, err := connectClient(lCtx, pp.addr, pname, strconv.FormatUint(firstXUID+500000+id, 10), cfg.Adapter)
							if err == nil {
								err = lobby.WaitJoinedSince(lCtx, joinBase, 5*time.Second, nil)
							}
							cancelL()
							if err != nil {
								if bc != nil {
									bc.Close()
								}
								recordFailDetail("login: " + err.Error())
								lgErrs.Add(1)
								return
							}
							latUS := uint64(time.Since(t0).Microseconds())
							lgCount.Add(1)
							lgMu.Lock()
							roundLgLats = append(roundLgLats, latUS)
							lgMu.Unlock()

							hold := time.NewTimer(2 * time.Second)
							select {
							case <-stopNew:
								hold.Stop()
								bc.Close()
								return
							case <-hold.C:
								bc.Close()
							}
						}
					}(cIdx)
				}

				if len(slow) > 0 {
					bgWG.Add(1)
					go func() {
						defer bgWG.Done()
						t := time.NewTimer(500 * time.Millisecond)
						select {
						case <-stopNew:
							t.Stop()
							return
						case <-t.C:
						}
						for _, sc := range slow {
							if !sc.closed.Load() {
								sc.PauseRead()
							}
						}
						var sWG sync.WaitGroup
						for _, sc := range slow {
							if sc.closed.Load() {
								continue
							}
							sWG.Add(1)
							go func(bc *BenchClient) {
								defer sWG.Done()
								for k := 0; k < 10; k++ {
									select {
									case <-stopNew:
										return
									default:
									}
									if err := hub.SendRawDeadline(bc.name, slowChunkRaw, time.Now().Add(200*time.Millisecond)); err != nil {
										return
									}
								}
							}(sc)
						}
						sWG.Wait()
						hold := time.NewTimer(1500 * time.Millisecond)
						select {
						case <-stopNew:
							hold.Stop()
						case <-hold.C:
						}
						for _, sc := range slow {
							if sc.closed.Load() {
								continue
							}
							sc.ResumeRead()
							for draining := true; draining; {
								select {
								case <-sc.pktCh:
								default:
									draining = false
								}
							}
							select {
							case <-sc.errCh:
								sc.Close()
								slDrops.Add(1)
							default:
							}
						}
					}()
				}

				bgWG.Add(1)
				go func() {
					defer bgWG.Done()
					motdTick := time.NewTicker(200 * time.Millisecond)
					defer motdTick.Stop()
					faultPeriod := time.Second / time.Duration(maxInt(1, nPlayers/50))
					if faultPeriod < 100*time.Millisecond {
						faultPeriod = 100 * time.Millisecond
					}
					faultTick := time.NewTicker(faultPeriod)
					defer faultTick.Stop()
					for {
						select {
						case <-stopNew:
							return
						case <-motdTick.C:
							updateFDPeak()
							t0 := time.Now()
							if err := probeMOTD(pp.addr); err != nil {
								select {
								case <-stopNew:
								default:
									mtErrs.Add(1)
								}
							} else {
								mtMu.Lock()
								roundMtLats = append(roundMtLats, uint64(time.Since(t0).Microseconds()))
								mtMu.Unlock()
							}
						case <-faultTick.C:
							go fireFaultPair(pp.addr)
						}
					}
				}()

				ws := startSampler(pp.pid, cfg.ClkTck)
				lats, dErrs, rwCnt, chkCnt, dMsg := runActiveWindow(active, hub, roundTicks, motionRaw, chunkRaw)
				rs := ws.Finish()
				close(stopNew)
				bgWG.Wait()

				if dMsg != "" {
					recordFailDetail("active: " + dMsg)
				}
				rounds = append(rounds, rs)
				roundRTTStats = append(roundRTTStats, summarizeLatency(lats))
				roundSwStats = append(roundSwStats, summarizeLatency(roundSwLats))
				roundLgStats = append(roundLgStats, summarizeLatency(roundLgLats))
				roundMtStats = append(roundMtStats, summarizeLatency(roundMtLats))
				totalDataErrs += dErrs
				totalSwitchErrs += int(swErrs.Load())
				totalLoginErrs += int(lgErrs.Load())
				totalMotdErrs += int(mtErrs.Load())
				totalSwitches += swCount.Load()
				totalLogins += lgCount.Load()
				totalRewrites += rwCnt
				totalChunks += chkCnt
				totalSlowDrops += slDrops.Load()
				if dErrs > 0 || swErrs.Load() > 0 || lgErrs.Load() > 0 {
					break
				}
			}

			time.Sleep(1500 * time.Millisecond)
			fdAfter := countProcFDs(pp.pid)

			walls := make([]float64, 0, len(rounds))
			cpus := make([]float64, 0, len(rounds))
			rsss := make([]float64, 0, len(rounds))
			vols := make([]float64, 0, len(rounds))
			nonvols := make([]float64, 0, len(rounds))
			maxHWM := 0.0
			for _, r := range rounds {
				walls = append(walls, r.WallMS)
				cpus = append(cpus, r.CPUSec)
				rsss = append(rsss, r.MeanRSSMiB)
				vols = append(vols, float64(r.VolCtxt))
				nonvols = append(nonvols, float64(r.NonVolCtxt))
				if r.VmHWMMiB > maxHWM {
					maxHWM = r.VmHWMMiB
				}
			}
			medWall := medianF64(walls)
			medCPU := medianF64(cpus)
			medRSS := medianF64(rsss)
			totalWallS := 0.0
			for _, w := range walls {
				totalWallS += w / 1000.0
			}
			if totalWallS <= 0 {
				totalWallS = 1.0
			}

			rttLat := medianLatencyStats(roundRTTStats)
			swLat := medianLatencyStats(roundSwStats)
			lgLat := medianLatencyStats(roundLgStats)
			mtLat := medianLatencyStats(roundMtStats)

			deltaKiB := medRSS*1024.0 - float64(baseRSSKiB)
			if deltaKiB < 0 {
				deltaKiB = 0
			}
			totalPkts := float64(rttLat.Samples)*2.0 + float64(totalRewrites) + float64(totalChunks)
			pktS := totalPkts / totalWallS
			mibS := (float64(totalChunks)*float64(chunkPayloadLen) + float64(rttLat.Samples)*64.0 + float64(totalRewrites)*32.0) / (1024.0 * 1024.0) / totalWallS

			status := "ok"
			errStr := ""
			extra := map[string]any{
				"cpu_util":               medCPU / (medWall / 1000.0),
				"base_rss_mib":           float64(baseRSSKiB) / 1024.0,
				"rss_per_conn_kib":       deltaKiB / float64(nPlayers),
				"median_vol_ctxt":        medianF64(vols),
				"median_nonvol_ctxt":     medianF64(nonvols),
				"active_players":         nActive,
				"switcher_players":       nSwitchers,
				"churn_slots":            nChurn,
				"slow_players":           nSlow,
				"slow_dropped":           totalSlowDrops,
				"verified_rewrites":      totalRewrites,
				"active_chunks_received": totalChunks,
				"completed_switches":     totalSwitches,
				"switch_rate_s":          float64(totalSwitches) / totalWallS,
				"switch_latency":         swLat,
				"completed_logins":       totalLogins,
				"login_rate_s":           float64(totalLogins) / totalWallS,
				"login_latency":          lgLat,
				"motd_latency":           mtLat,
				"motd_failed":            totalMotdErrs,
				"fd_before":              fdBefore,
				"fd_peak":                fdPeak,
				"fd_after":               fdAfter,
				"fd_delta":               fdAfter - fdBefore,
			}
			if totalDataErrs > 0 || totalSwitchErrs > 0 || totalLoginErrs > 0 {
				status = "failed"
				errStr = fmt.Sprintf("active_errs=%d switch_errs=%d login_errs=%d", totalDataErrs, totalSwitchErrs, totalLoginErrs)
				if firstFailDetail != "" {
					errStr += " (" + firstFailDetail + ")"
				}
				extra["logs_tail"] = pp.LogsTail(40)
				failedPrev = true
			}
			rep := ScenarioReport{
				Scenario:         name,
				Target:           cfg.Target,
				Protocol:         cfg.Protocol,
				Status:           status,
				Error:            errStr,
				Players:          nPlayers,
				Rounds:           rounds,
				MedianWallMS:     medWall,
				MedianCPUSec:     medCPU,
				MedianMeanRSSMiB: medRSS,
				MaxVmHWMMiB:      maxHWM,
				ThroughputMiBS:   &mibS,
				ThroughputPktS:   &pktS,
				Latency:          &rttLat,
				Extra:            extra,
			}
			logTierDone(cfg, rep)
			reports = append(reports, rep)
		}
	nextTier:
	}
	return reports
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}
