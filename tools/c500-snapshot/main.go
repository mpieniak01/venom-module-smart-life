// c500-snapshot reads one HEVC key frame from a Xiaomi C500 Pro and exits.
package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/AlexxIT/go2rtc/pkg/h264/annexb"
	"github.com/AlexxIT/go2rtc/pkg/xiaomi"
	"github.com/AlexxIT/go2rtc/pkg/xiaomi/crypto"
	"github.com/AlexxIT/go2rtc/pkg/xiaomi/miss"
)

const model = "chuangmi.camera.061a03"
const maxFrameSize = 4 << 20
const hevcCodecID = 5

type settings struct {
	Host   string `json:"host"`
	Device string `json:"device"`
	User   string `json:"user"`
	Token  string `json:"token"`
	Region string `json:"region"`
}

func loadSettings(name string) (settings, error) {
	file, err := os.Open(name)
	if err != nil {
		return settings{}, errors.New("camera configuration unavailable")
	}
	defer file.Close()

	var cfg settings
	decoder := json.NewDecoder(io.LimitReader(file, 8192))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&cfg); err != nil {
		return cfg, errors.New("invalid camera configuration")
	}
	addr := net.ParseIP(cfg.Host)
	if addr == nil || !addr.IsPrivate() || addr.To4() == nil || cfg.Region != "de" ||
		strings.TrimSpace(cfg.Device) == "" || strings.TrimSpace(cfg.User) == "" ||
		strings.TrimSpace(cfg.Token) == "" {
		return cfg, errors.New("expected a configured European C500 Pro on a private IPv4 address")
	}
	return cfg, nil
}

// Negotiate a session using the pinned MIT-licensed Xiaomi client. The
// cloud supplies session material, and media travels directly over LAN.
func connectCamera(cfg settings) (*miss.Client, error) {
	cloud := xiaomi.NewCloud("xiaomiio")
	if err := cloud.LoginWithToken(cfg.User, cfg.Token); err != nil {
		return nil, errors.New("Xiaomi account authentication failed")
	}
	public, private, err := crypto.GenerateKey()
	if err != nil {
		return nil, errors.New("unable to create a camera session key")
	}
	params, err := json.Marshal(map[string]string{
		"app_pubkey": hex.EncodeToString(public), "did": cfg.Device, "support_vendors": "TUTK_CS2_MTP",
	})
	if err != nil {
		return nil, errors.New("unable to encode the camera session request")
	}
	const europe = "https://de.api.io.mi.com/app"
	body, err := cloud.Request(europe, "/v2/device/miss_get_vendor", string(params), nil)
	if err != nil {
		return nil, errors.New("Xiaomi did not provide camera session credentials")
	}
	var session struct {
		Vendor struct {
			ID uint8 `json:"vendor"`
		} `json:"vendor"`
		PublicKey string `json:"public_key"`
		Signature string `json:"sign"`
	}
	if err := json.Unmarshal(body, &session); err != nil || session.Vendor.ID != 4 ||
		session.PublicKey == "" || session.Signature == "" {
		return nil, errors.New("Xiaomi did not negotiate the expected CS2 transport")
	}
	endpoint := url.URL{Scheme: "xiaomi", Host: cfg.Host}
	endpoint.RawQuery = url.Values{
		"model":          {model},
		"client_public":  {hex.EncodeToString(public)},
		"client_private": {hex.EncodeToString(private)},
		"device_public":  {session.PublicKey},
		"sign":           {session.Signature},
		"vendor":         {"cs2"},
	}.Encode()
	client, err := miss.NewClient(endpoint.String())
	if err != nil {
		return nil, errors.New("camera LAN connection failed")
	}
	return client, nil
}

type keyFrameReader struct {
	params [3][]byte
}

func (r *keyFrameReader) appendPacket(packet []byte) []byte {
	if len(packet) > maxFrameSize {
		return nil
	}
	nals := annexb.EncodeToAVCC(packet)
	key := false
	for remaining := nals; len(remaining) > 0; {
		size := annexb.AVCCNALUSize(remaining)
		if size < 6 {
			return nil
		}
		kind := (remaining[4] >> 1) & 63
		switch {
		case kind >= 32 && kind <= 34:
			r.params[kind-32] = bytes.Clone(remaining[:size])
		case kind >= 16 && kind <= 21:
			key = true
		}
		remaining = remaining[size:]
	}
	if !key || r.params[0] == nil || r.params[1] == nil || r.params[2] == nil {
		return nil
	}
	frame := bytes.Join([][]byte{r.params[0], r.params[1], r.params[2], nals}, nil)
	if len(frame) > maxFrameSize {
		return nil
	}
	return annexb.DecodeAVCC(frame, false)
}

func capture(cfg settings, writer io.Writer) error {
	client, err := connectCamera(cfg)
	if err != nil {
		return err
	}
	defer client.Close()
	deadline := time.Now().Add(10 * time.Second)
	_ = client.SetDeadline(deadline)
	if err = client.StartMedia("0", "2", "0"); err != nil {
		return errors.New("camera video start failed")
	}
	defer func() {
		_ = client.SetDeadline(time.Now().Add(250 * time.Millisecond))
		_ = client.StopMedia()
	}()
	var frames keyFrameReader
	for time.Now().Before(deadline) {
		packet, err := client.ReadPacket()
		if err != nil {
			break
		}
		if packet.CodecID != hevcCodecID {
			continue
		}
		if frame := frames.appendPacket(packet.Payload); frame != nil {
			_, err = writer.Write(frame)
			return err
		}
	}
	return errors.New("camera delivered no HEVC key frame")
}

func run(args []string, out io.Writer) error {
	if len(args) != 1 {
		return errors.New("usage: c500-snapshot <settings.json>")
	}
	cfg, err := loadSettings(args[0])
	if err != nil {
		return err
	}
	return capture(cfg, out)
}

func main() {
	if err := run(os.Args[1:], os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
