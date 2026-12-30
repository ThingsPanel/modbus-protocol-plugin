package services

import (
	"context"
	"encoding/binary"
	"io"
	"math"
	"net"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	httpclient "github.com/ThingsPanel/modbus-protocol-plugin/http_client"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
)

// Actual TCP loopback; synthesize response only after exact FC04 request.
func TestDirectFC04MatchedRead(t *testing.T) {
	for _, tc := range []struct {
		name            string
		body            []byte
		txDelta, proto  byte
		length          int
		dataType, order string
		want            float64
		ok              bool
	}{
		{"uint16", []byte{200, 4, 2, 0, 42}, 0, 0, 5, "uint16", "BIG", 42, true},
		{"float32_little", []byte{200, 4, 4, 0, 0, 0x48, 0x41}, 0, 0, 7, "float32", "LITTLE", 12.5, true},
		{"wrong_function", []byte{200, 3, 2, 0, 42}, 0, 0, 5, "uint16", "BIG", 0, false},
		{"wrong_unit", []byte{201, 4, 2, 0, 42}, 0, 0, 5, "uint16", "BIG", 0, false},
		{"wrong_tx", []byte{200, 4, 2, 0, 42}, 1, 0, 5, "uint16", "BIG", 0, false},
		{"wrong_proto", []byte{200, 4, 2, 0, 42}, 0, 1, 5, "uint16", "BIG", 0, false},
		{"wrong_count", []byte{200, 4, 1, 0, 42}, 0, 0, 5, "uint16", "BIG", 0, false},
		{"exception", []byte{200, 0x84, 2}, 0, 0, 3, "uint16", "BIG", 0, false},
		{"wrong_exception", []byte{200, 0x83, 2}, 0, 0, 3, "uint16", "BIG", 0, false},
		{"long_exception", []byte{200, 0x84, 2, 0, 0}, 0, 0, 5, "uint16", "BIG", 0, false},
		{"truncated", []byte{200, 4, 2, 0}, 0, 0, 5, "uint16", "BIG", 0, false},
		{"oversized", []byte{200, 4, 2, 0, 42}, 0, 0, 256, "uint16", "BIG", 0, false},
		{"nonfinite", []byte{200, 4, 4, 0, 0, 0x80, 0x7f}, 0, 0, 7, "float32", "LITTLE", 0, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ln, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			defer ln.Close()
			request := make(chan []byte, 1)
			qty := uint16(1)
			if tc.dataType == "float32" {
				qty = 2
			}
			go func() {
				c, e := ln.Accept()
				if e != nil {
					return
				}
				defer c.Close()
				c.SetDeadline(time.Now().Add(time.Second))
				q := make([]byte, 12)
				if _, e = io.ReadFull(c, q); e != nil {
					return
				}
				request <- q
				h := []byte{q[0], q[1] + tc.txDelta, 0, tc.proto, byte(tc.length >> 8), byte(tc.length)}
				_, _ = c.Write(append(h, tc.body...))
			}()
			raw := &tpconfig.CommandRaw{FunctionCode: 4, StartingAddress: 123, Quantity: qty, Endianess: tc.order, DataType: tc.dataType, DataIdetifierListStr: "reading"}
			d := httpclient.DirectDevice{Host: "127.0.0.1", Port: ln.Addr().(*net.TCPAddr).Port, UnitID: 200}
			got, e := readDirect(context.Background(), d, raw)
			select {
			case q := <-request:
				if q[6] != 200 || q[7] != 4 || binary.BigEndian.Uint16(q[8:10]) != 123 || binary.BigEndian.Uint16(q[10:]) != qty {
					t.Fatalf("unexpected request %x", q)
				}
			case <-time.After(time.Second):
				t.Fatal("did not exercise wire request")
			}
			if tc.ok && (e != nil || got["reading"] != tc.want) {
				t.Fatalf("unexpected %v %v", got, e)
			}
			if !tc.ok && (e == nil || got != nil) {
				t.Fatalf("malformed data accepted %v %v", got, e)
			}
		})
	}
}
func TestDirectFC04LayoutRejects(t *testing.T) {
	base := map[string]interface{}{"FunctionCode": float64(4), "StartingAddress": float64(65535), "Quantity": float64(1), "Interval": float64(5), "Endianess": "BIG", "DataType": "uint16", "DataIdentifierListStr": "value"}
	if _, e := parseDirectCommand(base); e != nil {
		t.Fatal(e)
	}
	for _, tc := range []struct {
		k string
		v interface{}
	}{
		{"FunctionCode", float64(5)}, {"FunctionCode", float64(2)}, {"FunctionCode", 3.5}, {"FunctionCode", math.NaN()},
		{"Quantity", float64(2)}, {"Quantity", float64(126)}, {"Quantity", float64(0)}, {"Interval", float64(86401)},
		{"Endianess", "unknown"}, {"DataType", "uint64"}, {"DataType", "string"}, {"DataType", "float32"}, {"DataIdentifierListStr", "a,a"}, {"DataIdentifierListStr", " "},
	} {
		old := base[tc.k]
		base[tc.k] = tc.v
		if _, e := parseDirectCommand(base); e == nil {
			t.Errorf("accepted %s=%v", tc.k, tc.v)
		}
		base[tc.k] = old
	}
}
func TestDirectTargetGatesSerializeAndCancel(t *testing.T) {
	var g directTargetGates
	var running, max atomic.Int32
	var wg sync.WaitGroup
	first := make(chan struct{})
	release := make(chan struct{})
	read := func() (map[string]interface{}, error) {
		n := running.Add(1)
		if n > max.Load() {
			max.Store(n)
		}
		defer running.Add(-1)
		return nil, nil
	}
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, _ = g.with(context.Background(), "127.0.0.1:502", func() (map[string]interface{}, error) {
			running.Add(1)
			defer running.Add(-1)
			close(first)
			<-release
			return nil, nil
		})
	}()
	<-first
	ctx, cancel := context.WithCancel(context.Background())
	cancelled := make(chan error, 1)
	go func() {
		_, err := g.with(ctx, "127.0.0.1:502", func() (map[string]interface{}, error) {
			t.Error("revoked queued read executed")
			return nil, nil
		})
		cancelled <- err
	}()
	deadline := time.Now().Add(time.Second)
	for {
		g.mu.Lock()
		refs := g.active["127.0.0.1:502"].refs
		g.mu.Unlock()
		if refs == 2 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("second reader did not queue")
		}
		time.Sleep(time.Millisecond)
	}
	cancel()
	select {
	case err := <-cancelled:
		if err != context.Canceled {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("queued revoked read did not cancel")
	}

	for i := 0; i < 12; i++ {
		wg.Add(1)
		go func() { defer wg.Done(); _, _ = g.with(context.Background(), "127.0.0.1:502", read) }()
	}
	// A different endpoint remains independent while the first is held.
	// Signal only after with has returned and its deferred map cleanup has
	// completed. A signal from inside the read races with the leak assertion.
	done := make(chan error, 1)
	go func() {
		_, err := g.with(context.Background(), "127.0.0.2:502", func() (map[string]interface{}, error) { return nil, nil })
		done <- err
	}()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("unrelated target blocked")
	}
	deadline = time.Now().Add(time.Second)
	for {
		g.mu.Lock()
		refs := g.active["127.0.0.1:502"].refs
		g.mu.Unlock()
		if refs == 13 {
			break
		}
		if max.Load() != 0 || time.Now().After(deadline) {
			t.Fatal("same-target readers failed to queue")
		}
		time.Sleep(time.Millisecond)
	}
	if running.Load() != 1 || max.Load() != 0 {
		t.Fatal("same-target reader ran while first active")
	}
	close(release)
	wg.Wait()
	if max.Load() != 1 {
		t.Fatalf("same target concurrent reads: %d", max.Load())
	}
	g.mu.Lock()
	remaining := len(g.active)
	g.mu.Unlock()
	if remaining != 0 {
		t.Fatal("target gates leaked")
	}
}
