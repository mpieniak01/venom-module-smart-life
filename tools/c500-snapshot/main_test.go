package main

import (
	"bytes"
	"testing"
)

func annexNAL(kind byte) []byte {
	return []byte{0, 0, 0, 1, kind << 1, 1, 0x80}
}

func TestKeyFrameRequiresParametersAndRandomAccessPicture(t *testing.T) {
	var reader keyFrameReader
	if frame := reader.appendPacket(annexNAL(19)); frame != nil {
		t.Fatal("returned a picture without decoder parameters")
	}
	for kind := byte(32); kind <= 34; kind++ {
		if frame := reader.appendPacket(annexNAL(kind)); frame != nil {
			t.Fatal("returned a picture for a parameter packet")
		}
	}
	if frame := reader.appendPacket(annexNAL(1)); frame != nil {
		t.Fatal("returned an inter-predicted picture")
	}
	want := bytes.Join([][]byte{annexNAL(32), annexNAL(33), annexNAL(34), annexNAL(19)}, nil)
	if frame := reader.appendPacket(annexNAL(19)); !bytes.Equal(frame, want) {
		t.Fatalf("unexpected key frame: %x", frame)
	}
}
