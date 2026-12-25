package main

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"strconv"
	"sync"
	"sync/atomic"
	"time"

	"github.com/df-mc/go-nethernet"
	"github.com/df-mc/go-nethernet/endpoint"
	"github.com/go-gl/mathgl/mgl32"
	"github.com/google/uuid"
	"github.com/pion/webrtc/v4"
	"github.com/sandertv/gophertunnel/minecraft/protocol"
	"github.com/sandertv/gophertunnel/minecraft/protocol/login"
	"github.com/sandertv/gophertunnel/minecraft/protocol/packet"
)

func discardLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

var (
	loopbackAPIOnce sync.Once
	loopbackAPIInst *webrtc.API
	sharedSkinData  = base64.StdEncoding.EncodeToString(make([]byte, 64*64*4))
	sharedSkinPatch = base64.StdEncoding.EncodeToString([]byte(`{"geometry":{"default":"geometry.humanoid.custom"}}`))
)

func sharedLoopbackAPI() *webrtc.API {
	loopbackAPIOnce.Do(func() {
		var se webrtc.SettingEngine
		se.SetNetworkTypes([]webrtc.NetworkType{webrtc.NetworkTypeUDP4})
		se.SetIncludeLoopbackCandidate(true)
		se.SetInterfaceFilter(func(name string) bool { return name == "lo" })
		loopbackAPIInst = webrtc.NewAPI(webrtc.WithSettingEngine(se))
	})
	return loopbackAPIInst
}

func freePort() (int, error) {
	for i := 0; i < 64; i++ {
		udp, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 0})
		if err != nil {
			return 0, err
		}
		port := udp.LocalAddr().(*net.UDPAddr).Port
		tcp, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1), Port: port})
		if err == nil {
			tcp.Close()
			udp.Close()
			return port, nil
		}
		udp.Close()
	}
	return 0, errors.New("no free dual tcp/udp port")
}


func encodePacket(pk packet.Packet) []byte {
	buf := bytes.NewBuffer(make([]byte, 0, 128))
	_ = (&packet.Header{PacketID: pk.ID()}).Write(buf)
	pk.Marshal(protocol.NewWriter(buf, 0))
	return buf.Bytes()
}

func decodePacket(raw []byte, pool packet.Pool) (packet.Packet, uint32, error) {
	buf := bytes.NewBuffer(raw)
	h := &packet.Header{}
	if err := h.Read(buf); err != nil {
		return nil, 0, err
	}
	fn, ok := pool[h.PacketID]
	if !ok {
		return &packet.Unknown{PacketID: h.PacketID}, h.PacketID, nil
	}
	pk := fn()
	var parseErr error
	func() {
		defer func() {
			if r := recover(); r != nil {
				parseErr = fmt.Errorf("packet %d decode panic: %v", h.PacketID, r)
			}
		}()
		pk.Marshal(protocol.NewReader(buf, 0, false))
	}()
	if parseErr != nil {
		return nil, h.PacketID, parseErr
	}
	return pk, h.PacketID, nil
}

type backendPeer struct {
	name string
	conn *nethernet.Conn
	enc  *packet.Encoder
	mu   sync.Mutex
}

func (bp *backendPeer) send(pk packet.Packet) error {
	raw := encodePacket(pk)
	bp.mu.Lock()
	defer bp.mu.Unlock()
	return bp.enc.Encode([][]byte{raw})
}

func (bp *backendPeer) sendRaw(raw []byte) error {
	bp.mu.Lock()
	defer bp.mu.Unlock()
	return bp.enc.Encode([][]byte{raw})
}

type MockBackend struct {
	name       string
	runtimeID  uint64
	adapter    ProtoAdapter
	addr       string
	port       int
	httpSrv    *http.Server
	nnLn       *nethernet.Listener
	mu         sync.RWMutex
	peers      map[string]*backendPeer
	joinEpoch  map[string]uint64
	joinNotify chan struct{}
	joinedCh   chan string
	closed     atomic.Bool
}

func startMockBackend(name string, runtimeID uint64, adapter ProtoAdapter) (*MockBackend, error) {
	key, err := ecdsa.GenerateKey(elliptic.P384(), rand.Reader)
	if err != nil {
		return nil, err
	}
	log := discardLogger()
	handler := endpoint.HandlerConfig{Logger: log}.New()
	handler.Status(endpoint.Status{
		ServerName:     name,
		Protocol:       int(adapter.ProtocolID),
		Version:        adapter.GameVersion,
		LevelName:      name,
		PlayerCount:    0,
		MaxPlayerCount: 2000,
		GameType:       endpoint.GameTypeCreative,
	})
	nnLn, err := nethernet.ListenConfig{
		Log: log,
		API: sharedLoopbackAPI(),
		IssueServerIdentity: func(context.Context) (*nethernet.Identity, error) {
			return nethernet.SelfSignedIdentity(key, "self")
		},
		DisableTrickleICE: true,
		ConnContext: func(parent context.Context, _ *nethernet.Conn) (context.Context, context.CancelFunc) {
			return context.WithTimeout(parent, 15*time.Second)
		},
	}.Listen(handler)
	if err != nil {
		return nil, err
	}
	tcpLn, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		nnLn.Close()
		return nil, err
	}
	httpSrv := &http.Server{Handler: handler}
	go httpSrv.Serve(tcpLn)

	mb := &MockBackend{
		name:       name,
		runtimeID:  runtimeID,
		adapter:    adapter,
		addr:       tcpLn.Addr().String(),
		port:       tcpLn.Addr().(*net.TCPAddr).Port,
		httpSrv:    httpSrv,
		nnLn:       nnLn,
		peers:      make(map[string]*backendPeer),
		joinEpoch:  make(map[string]uint64),
		joinNotify: make(chan struct{}),
		joinedCh:   make(chan string, 4096),
	}
	go mb.acceptLoop()
	return mb, nil
}

func (mb *MockBackend) acceptLoop() {
	for {
		c, err := mb.nnLn.Accept()
		if err != nil {
			return
		}
		go mb.handleConn(c.(*nethernet.Conn))
	}
}

func (mb *MockBackend) handleConn(conn *nethernet.Conn) {
	defer conn.Close()
	enc := packet.NewEncoder(conn)
	dec := packet.NewDecoder(conn)
	dec.DisableBatchPacketLimit()
	pool := mb.adapter.ClientPool()
	bp := &backendPeer{conn: conn, enc: enc}
	defer func() {
		if bp.name != "" {
			mb.mu.Lock()
			if cur, ok := mb.peers[bp.name]; ok && cur == bp {
				delete(mb.peers, bp.name)
			}
			mb.mu.Unlock()
		}
	}()

	stage := 0
	for {
		raws, err := dec.Decode()
		if err != nil {
			return
		}
		for _, raw := range raws {
			pk, pid, err := decodePacket(raw, pool)
			if err != nil {
				continue
			}
			switch pid {
			case packet.IDRequestNetworkSettings:
				if stage != 0 {
					continue
				}
				_ = bp.send(&packet.NetworkSettings{
					CompressionThreshold: 1,
					CompressionAlgorithm: packet.CompressionAlgorithmFlate,
				})
				bp.mu.Lock()
				enc.EnableCompression(packet.FlateCompression, 1)
				dec.EnableCompression(packet.FlateCompression, 16*1024*1024)
				bp.mu.Unlock()
				stage = 1
			case packet.IDLogin:
				lp, ok := pk.(*packet.Login)
				if !ok {
					return
				}
				idData, _, _, err := login.Parse(lp.ConnectionRequest, nil)
				if err != nil {
					return
				}
				bp.name = idData.DisplayName
				if bp.name == "" {
					bp.name = idData.XUID
				}
				_ = bp.send(&packet.PlayStatus{Status: packet.PlayStatusLoginSuccess})
				_ = bp.send(&packet.ResourcePacksInfo{})
				stage = 2
			case packet.IDClientToServerHandshake:
			case packet.IDResourcePackClientResponse:
				rp, ok := pk.(*packet.ResourcePackClientResponse)
				if !ok {
					continue
				}
				if rp.Response == packet.PackResponseAllPacksDownloaded {
					_ = bp.send(&packet.ResourcePackStack{BaseGameVersion: "*"})
				} else if rp.Response == packet.PackResponseCompleted {
					_ = bp.send(&packet.StartGame{
						EntityUniqueID:  int64(mb.runtimeID),
						EntityRuntimeID: mb.runtimeID,
						PlayerGameMode:  packet.GameTypeCreative,
						PlayerPosition:  mgl32.Vec3{0, 64, 0},
						Dimension:       0,
						Generator:       1,
						WorldGameMode:   packet.GameTypeCreative,
						WorldName:       mb.name,
						LevelID:         mb.name,
						BaseGameVersion: "*",
						GameVersion:     mb.adapter.GameVersion,
					})
					_ = bp.send(&packet.ItemRegistry{})
					_ = bp.send(&packet.AvailableCommands{})
					stage = 3
				}
			case packet.IDRequestChunkRadius:
				rcr, _ := pk.(*packet.RequestChunkRadius)
				rad := int32(8)
				if rcr != nil && rcr.ChunkRadius > 0 {
					rad = rcr.ChunkRadius
				}
				_ = bp.send(&packet.ChunkRadiusUpdated{ChunkRadius: rad})
				_ = bp.send(&packet.PlayStatus{Status: packet.PlayStatusPlayerSpawn})
			case packet.IDSetLocalPlayerAsInitialised:
				if stage < 4 {
					stage = 4
					mb.mu.Lock()
					mb.peers[bp.name] = bp
					mb.joinEpoch[bp.name]++
					close(mb.joinNotify)
					mb.joinNotify = make(chan struct{})
					mb.mu.Unlock()
					select {
					case mb.joinedCh <- bp.name:
					default:
					}
					_ = bp.send(&packet.AddActor{
						EntityUniqueID:  int64(mb.runtimeID * 100),
						EntityRuntimeID: mb.runtimeID * 100,
						EntityType:      "minecraft:pig",
						Position:        mgl32.Vec3{1, 64, 1},
					})
					_ = bp.send(&packet.LevelChunk{
						Position:      protocol.ChunkPos{0, 0},
						Dimension:     0,
						SubChunkCount: 1,
						RawPayload:    []byte{0},
					})
				}
			case packet.IDText:
				if tp, ok := pk.(*packet.Text); ok && stage >= 4 {
					_ = bp.send(&packet.Text{
						TextType:   packet.TextTypeChat,
						SourceName: bp.name,
						Message:    tp.Message,
					})
				}
			}
		}
	}
}

func (mb *MockBackend) Send(name string, pk packet.Packet) error {
	mb.mu.RLock()
	bp := mb.peers[name]
	mb.mu.RUnlock()
	if bp == nil {
		return fmt.Errorf("peer %s not found on %s", name, mb.name)
	}
	return bp.send(pk)
}

func (mb *MockBackend) SendRaw(name string, raw []byte) error {
	mb.mu.RLock()
	bp := mb.peers[name]
	mb.mu.RUnlock()
	if bp == nil {
		return fmt.Errorf("peer %s not found on %s", name, mb.name)
	}
	return bp.sendRaw(raw)
}

func (mb *MockBackend) SendRawDeadline(name string, raw []byte, deadline time.Time) error {
	mb.mu.RLock()
	bp := mb.peers[name]
	mb.mu.RUnlock()
	if bp == nil {
		return fmt.Errorf("peer %s not found on %s", name, mb.name)
	}
	bp.mu.Lock()
	defer bp.mu.Unlock()
	_ = bp.conn.SetWriteDeadline(deadline)
	err := bp.enc.Encode([][]byte{raw})
	_ = bp.conn.SetWriteDeadline(time.Time{})
	return err
}

func (mb *MockBackend) ClosePeer(name string) {
	mb.mu.RLock()
	bp := mb.peers[name]
	mb.mu.RUnlock()
	if bp != nil {
		_ = bp.conn.Close()
	}
}

func (mb *MockBackend) SnapshotJoinEpochs(names []string) map[string]uint64 {
	mb.mu.RLock()
	defer mb.mu.RUnlock()
	out := make(map[string]uint64, len(names))
	for _, n := range names {
		out[n] = mb.joinEpoch[n]
	}
	return out
}

func (mb *MockBackend) WaitJoinedSince(ctx context.Context, base map[string]uint64, timeout time.Duration, onJoin func(name string)) error {
	pending := make(map[string]uint64, len(base))
	for k, v := range base {
		pending[k] = v
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	for len(pending) > 0 {
		mb.mu.RLock()
		var ready []string
		for name, prev := range pending {
			if mb.joinEpoch[name] > prev {
				ready = append(ready, name)
			}
		}
		ch := mb.joinNotify
		mb.mu.RUnlock()
		for _, name := range ready {
			delete(pending, name)
			if onJoin != nil {
				onJoin(name)
			}
		}
		if len(pending) == 0 {
			return nil
		}
		select {
		case <-ch:
		case <-ctx.Done():
			return ctx.Err()
		case <-timer.C:
			missing := make([]string, 0, len(pending))
			for k := range pending {
				missing = append(missing, k)
			}
			return fmt.Errorf("backend %s timed out waiting for %d/%d joins (missing: %v)", mb.name, len(base)-len(pending), len(base), missing)
		}
	}
	return nil
}

func (mb *MockBackend) WaitJoinedNames(ctx context.Context, names []string, timeout time.Duration, onJoin func(name string)) error {
	want := make(map[string]bool, len(names))
	for _, n := range names {
		want[n] = true
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	for len(want) > 0 {
		select {
		case name := <-mb.joinedCh:
			if want[name] {
				delete(want, name)
				if onJoin != nil {
					onJoin(name)
				}
			}
		case <-ctx.Done():
			return ctx.Err()
		case <-timer.C:
			missing := make([]string, 0, len(want))
			for k := range want {
				missing = append(missing, k)
			}
			return fmt.Errorf("backend %s timed out waiting for %d/%d joins (missing: %v)", mb.name, len(names)-len(want), len(names), missing)
		}
	}
	return nil
}

func (mb *MockBackend) DrainJoined() {
	for {
		select {
		case <-mb.joinedCh:
		default:
			return
		}
	}
}

func (mb *MockBackend) Close() {
	if mb.closed.Swap(true) {
		return
	}
	_ = mb.httpSrv.Close()
	_ = mb.nnLn.Close()
}

type BenchClient struct {
	name      string
	xuid      string
	adapter   ProtoAdapter
	conn      *nethernet.Conn
	enc       *packet.Encoder
	dec       *packet.Decoder
	pool      packet.Pool
	clientRID uint64
	sendMu    sync.Mutex
	pktCh     chan packet.Packet
	errCh     chan error
	closed    atomic.Bool
	pauseMu   sync.Mutex
	pauseCond *sync.Cond
	paused    bool
}

func connectClient(ctx context.Context, proxyAddr, name, xuid string, adapter ProtoAdapter) (*BenchClient, error) {
	key, err := ecdsa.GenerateKey(elliptic.P384(), rand.Reader)
	if err != nil {
		return nil, err
	}
	id, err := nethernet.SelfSignedIdentity(key, "self")
	if err != nil {
		return nil, err
	}
	log := discardLogger()
	sig := endpoint.ClientConfig{
		Logger: log,
		HTTPClient: &http.Client{
			Timeout: 10 * time.Second,
			Transport: &http.Transport{
				DisableKeepAlives: true,
			},
		},
	}.New()
	dialer := nethernet.Dialer{
		Identity:          id,
		Log:               log,
		API:               sharedLoopbackAPI(),
		DisableTrickleICE: true,
	}
	baseURL := "http://" + proxyAddr
	conn, err := dialer.DialContext(ctx, baseURL, sig)
	if err != nil {
		return nil, fmt.Errorf("dial: %w", err)
	}

	bc := &BenchClient{
		name:    name,
		xuid:    xuid,
		adapter: adapter,
		conn:    conn,
		enc:     packet.NewEncoder(conn),
		dec:     packet.NewDecoder(conn),
		pool:    adapter.ServerPool(),
		pktCh:   make(chan packet.Packet, 512),
		errCh:   make(chan error, 1),
	}
	bc.pauseCond = sync.NewCond(&bc.pauseMu)
	bc.dec.DisableBatchPacketLimit()

	if err := bc.write(&packet.RequestNetworkSettings{ClientProtocol: adapter.ProtocolID}); err != nil {
		conn.Close()
		return nil, err
	}
	nsPk, err := bc.readOneDirect(ctx, 10*time.Second)
	if err != nil {
		conn.Close()
		return nil, fmt.Errorf("read NetworkSettings: %w", err)
	}
	ns, ok := nsPk.(*packet.NetworkSettings)
	if !ok {
		conn.Close()
		return nil, fmt.Errorf("expected NetworkSettings, got %T", nsPk)
	}
	comp, ok := packet.CompressionByID(ns.CompressionAlgorithm)
	if !ok {
		comp = packet.FlateCompression
	}
	bc.enc.EnableCompression(comp, int(ns.CompressionThreshold))
	bc.dec.EnableCompression(comp, 16*1024*1024)

	idData := login.IdentityData{
		XUID:        xuid,
		Identity:    uuid.NewSHA1(uuid.NameSpaceOID, []byte("bench:"+xuid)).String(),
		DisplayName: name,
	}
	clientData := login.ClientData{
		DeviceOS:          7,
		DeviceModel:       "BenchDevice",
		GameVersion:       adapter.GameVersion,
		LanguageCode:      "en_GB",
		ServerAddress:     proxyAddr,
		SkinID:            "bench_skin",
		SkinImageWidth:    64,
		SkinImageHeight:   64,
		SkinData:          sharedSkinData,
		SkinResourcePatch: sharedSkinPatch,
		ThirdPartyName:    name,
	}
	if err := bc.write(&packet.Login{
		ClientProtocol:    adapter.ProtocolID,
		ConnectionRequest: login.EncodeOffline(idData, clientData, key, false),
	}); err != nil {
		conn.Close()
		return nil, err
	}

	go bc.readLoop()

	timer := time.NewTimer(10 * time.Second)
	defer timer.Stop()
	gotStart := false
	for {
		select {
		case pk := <-bc.pktCh:
			switch p := pk.(type) {
			case *packet.ServerToClientHandshake:
				_ = bc.write(&packet.ClientToServerHandshake{})
			case *packet.PlayStatus:
				if p.Status == packet.PlayStatusLoginSuccess {
					_ = bc.write(&packet.ClientCacheStatus{Enabled: false})
				} else if p.Status == packet.PlayStatusPlayerSpawn && gotStart {
					_ = bc.write(&packet.SetLocalPlayerAsInitialised{EntityRuntimeID: bc.clientRID})
					return bc, nil
				} else if p.Status != packet.PlayStatusPlayerSpawn {
					bc.Close()
					return nil, fmt.Errorf("refused play status %d", p.Status)
				}
			case *packet.ResourcePacksInfo:
				_ = bc.write(&packet.ResourcePackClientResponse{Response: packet.PackResponseAllPacksDownloaded})
			case *packet.ResourcePackStack:
				_ = bc.write(&packet.ResourcePackClientResponse{Response: packet.PackResponseCompleted})
			case *packet.StartGame:
				bc.clientRID = p.EntityRuntimeID
				gotStart = true
				_ = bc.write(&packet.RequestChunkRadius{ChunkRadius: 8, MaxChunkRadius: 8})
			case *packet.Disconnect:
				bc.Close()
				return nil, fmt.Errorf("disconnected during login: %s", p.Message)
			}
		case err := <-bc.errCh:
			bc.Close()
			return nil, fmt.Errorf("login read error: %w", err)
		case <-ctx.Done():
			bc.Close()
			return nil, fmt.Errorf("login canceled: %w", ctx.Err())
		case <-timer.C:
			bc.Close()
			return nil, errors.New("login timeout (10s)")
		}
	}
}

func (bc *BenchClient) write(pk packet.Packet) error {
	raw := encodePacket(pk)
	bc.sendMu.Lock()
	defer bc.sendMu.Unlock()
	return bc.enc.Encode([][]byte{raw})
}

func (bc *BenchClient) readOneDirect(ctx context.Context, timeout time.Duration) (packet.Packet, error) {
	type res struct {
		pk  packet.Packet
		err error
	}
	ch := make(chan res, 1)
	go func() {
		raws, err := bc.dec.Decode()
		if err != nil {
			ch <- res{nil, err}
			return
		}
		if len(raws) == 0 {
			ch <- res{nil, errors.New("empty batch")}
			return
		}
		pk, _, err := decodePacket(raws[0], bc.pool)
		ch <- res{pk, err}
	}()
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	select {
	case r := <-ch:
		return r.pk, r.err
	case <-ctx.Done():
		bc.Close()
		return nil, ctx.Err()
	case <-timer.C:
		bc.Close()
		return nil, fmt.Errorf("timeout (%v)", timeout)
	}
}

func (bc *BenchClient) PauseRead() {
	bc.pauseMu.Lock()
	bc.paused = true
	bc.pauseMu.Unlock()
}

func (bc *BenchClient) ResumeRead() {
	bc.pauseMu.Lock()
	bc.paused = false
	bc.pauseCond.Broadcast()
	bc.pauseMu.Unlock()
}

func (bc *BenchClient) readLoop() {
	for {
		bc.pauseMu.Lock()
		for bc.paused && !bc.closed.Load() {
			bc.pauseCond.Wait()
		}
		bc.pauseMu.Unlock()
		if bc.closed.Load() {
			return
		}
		raws, err := bc.dec.Decode()
		if err != nil {
			select {
			case bc.errCh <- err:
			default:
			}
			return
		}
		for _, raw := range raws {
			pk, _, err := decodePacket(raw, bc.pool)
			if err != nil {
				continue
			}
			select {
			case bc.pktCh <- pk:
			default:
				select {
				case bc.errCh <- errors.New("client recv queue overflow"):
				default:
				}
				return
			}
		}
	}
}

func (bc *BenchClient) Close() {
	if bc.closed.Swap(true) {
		return
	}
	bc.pauseMu.Lock()
	bc.paused = false
	bc.pauseCond.Broadcast()
	bc.pauseMu.Unlock()
	_ = bc.conn.Close()
}


func makePayloadString(length int) string {
	var state uint32 = 0x2545f491
	b := make([]byte, length)
	for i := range b {
		state ^= state << 13
		state ^= state >> 17
		state ^= state << 5
		b[i] = byte('a' + (state % 8))
	}
	return string(b)
}

func probeMOTD(proxyAddr string) error {
	c := &http.Client{Timeout: 5 * time.Second}
	resp, err := c.Get("http://" + proxyAddr + "/v1/join")
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	_, _ = io.ReadAll(resp.Body)
	if resp.StatusCode != 200 {
		return fmt.Errorf("motd status %d", resp.StatusCode)
	}
	return nil
}

func joinNewPlayers(proxyAddr string, lobby *MockBackend, startID, count int, adapter ProtoAdapter) ([]*BenchClient, error) {
	if count <= 0 {
		return nil, nil
	}
	clients := make([]*BenchClient, 0, count)
	done := 0
	for done < count {
		wave := 16
		if startID == 0 && done == 0 {
			wave = 1
		}
		if done+wave > count {
			wave = count - done
		}
		batch := make([]*BenchClient, wave)
		waveCtx, cancelWave := context.WithTimeout(context.Background(), 15*time.Second)
		var firstErrMu sync.Mutex
		var firstErr error
		var wg sync.WaitGroup
		expectedNames := make([]string, wave)
		for i := 0; i < wave; i++ {
			expectedNames[i] = fmt.Sprintf("Player%d", startID+done+i)
		}
		joinBase := lobby.SnapshotJoinEpochs(expectedNames)
		for i := 0; i < wave; i++ {
			id := startID + done + i
			wg.Add(1)
			go func(slot, pid int) {
				defer wg.Done()
				c, err := connectClient(waveCtx, proxyAddr, fmt.Sprintf("Player%d", pid), strconv.FormatUint(firstXUID+uint64(pid), 10), adapter)
				batch[slot] = c
				if err != nil {
					firstErrMu.Lock()
					if firstErr == nil {
						firstErr = fmt.Errorf("Player%d join failed: %w", pid, err)
					}
					firstErrMu.Unlock()
					cancelWave()
				}
			}(i, id)
		}
		drainErr := make(chan error, 1)
		go func() {
			drainErr <- lobby.WaitJoinedSince(waveCtx, joinBase, 15*time.Second, nil)
		}()
		wg.Wait()
		dErr := <-drainErr
		cancelWave()
		if firstErr != nil || dErr != nil {
			for _, c := range batch {
				if c != nil {
					c.Close()
				}
			}
			for _, c := range clients {
				c.Close()
			}
			if firstErr != nil {
				return nil, firstErr
			}
			return nil, dErr
		}
		clients = append(clients, batch...)
		done += wave
	}
	time.Sleep(150 * time.Millisecond)
	return clients, nil
}

func switchPlayers(clients []*BenchClient, toBackend *MockBackend, dstName, markerTag string) ([]uint64, error) {
	n := len(clients)
	startTimes := make(map[string]time.Time, n)
	var stMu sync.Mutex
	lats := make([]uint64, n)
	errs := make([]error, n)
	swCtx, cancelSw := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancelSw()
	var firstErrMu sync.Mutex
	var firstErr error
	recordErr := func(idx int, err error) {
		errs[idx] = err
		firstErrMu.Lock()
		if firstErr == nil {
			firstErr = err
		}
		firstErrMu.Unlock()
		cancelSw()
	}
	var wg sync.WaitGroup
	expectedNames := make([]string, n)

	for i, c := range clients {
		expectedNames[i] = c.name
		expected := fmt.Sprintf("SW:%s:%s", markerTag, c.name)
		wg.Add(1)
		go func(idx int, bc *BenchClient, exp string) {
			defer wg.Done()
			var lastTexts []string
			for {
				select {
				case pk := <-bc.pktCh:
					switch p := pk.(type) {
					case *packet.ChangeDimension:
						_ = bc.write(&packet.PlayerAction{
							EntityRuntimeID: bc.clientRID,
							ActionType:      protocol.PlayerActionDimensionChangeDone,
						})
					case *packet.PlayStatus:
						if p.Status == packet.PlayStatusPlayerSpawn {
							_ = bc.write(&packet.SetLocalPlayerAsInitialised{EntityRuntimeID: bc.clientRID})
						}
					case *packet.Text:
						if p.Message == exp {
							stMu.Lock()
							t0 := startTimes[bc.name]
							stMu.Unlock()
							lats[idx] = uint64(time.Since(t0).Microseconds())
							return
						}
						if len(lastTexts) < 5 {
							lastTexts = append(lastTexts, p.Message)
						}
					case *packet.Disconnect:
						recordErr(idx, fmt.Errorf("%s disconnected during switch: %s", bc.name, p.Message))
						return
					}
				case err := <-bc.errCh:
					recordErr(idx, fmt.Errorf("%s switch recv err: %w", bc.name, err))
					return
				case <-swCtx.Done():
					recordErr(idx, fmt.Errorf("%s switch timeout waiting for %s (texts: %v)", bc.name, exp, lastTexts))
					return
				}
			}
		}(i, c, expected)
	}

	joinBase := toBackend.SnapshotJoinEpochs(expectedNames)
	joinDone := make(chan error, 1)
	go func() {
		joinDone <- toBackend.WaitJoinedSince(swCtx, joinBase, 10*time.Second, func(name string) {
			_ = toBackend.Send(name, &packet.Text{
				TextType: packet.TextTypeRaw,
				Message:  fmt.Sprintf("SW:%s:%s", markerTag, name),
			})
		})
	}()

	for _, c := range clients {
		if swCtx.Err() != nil {
			break
		}
		stMu.Lock()
		startTimes[c.name] = time.Now()
		stMu.Unlock()
		if err := c.write(&packet.CommandRequest{
			CommandLine: "/server " + dstName,
			CommandOrigin: protocol.CommandOrigin{
				Origin: protocol.CommandOriginPlayer,
				UUID:   uuid.New(),
			},
			Version: "latest",
		}); err != nil {
			cancelSw()
			wg.Wait()
			<-joinDone
			return nil, fmt.Errorf("%s send /server: %w", c.name, err)
		}
	}

	jErr := <-joinDone
	wg.Wait()
	if firstErr != nil {
		return nil, firstErr
	}
	if jErr != nil {
		return nil, jErr
	}
	return lats, nil
}

func switchPlayersPrimed(clients []*BenchClient, toBackend *MockBackend, dstName, markerTag string) ([]uint64, error) {
	if len(clients) <= 1 {
		return switchPlayers(clients, toBackend, dstName, markerTag)
	}
	l0, err := switchPlayers(clients[:1], toBackend, dstName, markerTag+"p")
	if err != nil {
		return nil, err
	}
	rest, err := switchPlayers(clients[1:], toBackend, dstName, markerTag)
	if err != nil {
		return nil, err
	}
	return append(l0, rest...), nil
}

func switchPlayersBatched(clients []*BenchClient, toBackend *MockBackend, dstName, markerTag string, batchSize int, primeFirst bool) error {
	if len(clients) == 0 {
		return nil
	}
	start := 0
	if primeFirst {
		if _, err := switchPlayers(clients[:1], toBackend, dstName, markerTag+"p"); err != nil {
			return err
		}
		start = 1
	}
	for i := start; i < len(clients); i += batchSize {
		end := i + batchSize
		if end > len(clients) {
			end = len(clients)
		}
		if _, err := switchPlayers(clients[i:end], toBackend, dstName, fmt.Sprintf("%s_%d", markerTag, i)); err != nil {
			return err
		}
	}
	return nil
}

func switchSinglePlayer(ctx context.Context, bc *BenchClient, toBackend *MockBackend, dstName, markerTag string) (uint64, error) {
	expected := fmt.Sprintf("SW:%s:%s", markerTag, bc.name)
	joinBase := toBackend.SnapshotJoinEpochs([]string{bc.name})
	joinDone := make(chan error, 1)
	go func() {
		joinDone <- toBackend.WaitJoinedSince(ctx, joinBase, 10*time.Second, func(name string) {
			_ = toBackend.Send(name, &packet.Text{
				TextType: packet.TextTypeRaw,
				Message:  expected,
			})
		})
	}()
	t0 := time.Now()
	if err := bc.write(&packet.CommandRequest{
		CommandLine: "/server " + dstName,
		CommandOrigin: protocol.CommandOrigin{
			Origin: protocol.CommandOriginPlayer,
			UUID:   uuid.New(),
		},
		Version: "latest",
	}); err != nil {
		return 0, fmt.Errorf("%s send /server: %w", bc.name, err)
	}
	for {
		select {
		case pk := <-bc.pktCh:
			switch p := pk.(type) {
			case *packet.ChangeDimension:
				_ = bc.write(&packet.PlayerAction{
					EntityRuntimeID: bc.clientRID,
					ActionType:      protocol.PlayerActionDimensionChangeDone,
				})
			case *packet.PlayStatus:
				if p.Status == packet.PlayStatusPlayerSpawn {
					_ = bc.write(&packet.SetLocalPlayerAsInitialised{EntityRuntimeID: bc.clientRID})
				}
			case *packet.Text:
				if p.Message == expected {
					<-joinDone
					return uint64(time.Since(t0).Microseconds()), nil
				}
			case *packet.Disconnect:
				return 0, fmt.Errorf("%s disconnected during switch: %s", bc.name, p.Message)
			}
		case err := <-bc.errCh:
			return 0, fmt.Errorf("%s switch recv err: %w", bc.name, err)
		case <-ctx.Done():
			return 0, fmt.Errorf("%s switch timeout waiting for %s", bc.name, expected)
		}
	}
}

