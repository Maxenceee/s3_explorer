package main

import (
	"context"
	"testing"
)

func TestAppBeforeCloseNoTasks(t *testing.T) {
	app := NewApp()
	prevent := app.beforeClose(context.Background())
	if prevent {
		t.Fatalf("expected beforeClose to return false (allow close) when no tasks exist, got true")
	}
}
