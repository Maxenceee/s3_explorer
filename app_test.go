package main

import (
	"context"
	"testing"
	"time"
)

func TestAppBeforeCloseNoTasks(t *testing.T) {
	app := NewApp()
	prevent := app.beforeClose(context.Background())
	if prevent {
		t.Fatalf("expected beforeClose to return false (allow close) when no tasks exist, got true")
	}
}

func TestAppBeforeCloseCompletedTasksOnly(t *testing.T) {
	app := NewApp()
	// Add an instant task that completes immediately
	app.taskManager.Submit("Instant Task", func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		return "Done", nil
	})

	// Wait for goroutine to finish
	for i := 0; i < 50; i++ {
		if app.taskManager.RunningTaskCount() == 0 && app.taskManager.TotalTaskCount() == 1 {
			break
		}
		// brief yield
		time.Sleep(10 * time.Millisecond)
	}

	if app.taskManager.RunningTaskCount() != 0 {
		t.Fatalf("expected 0 running tasks, got %d", app.taskManager.RunningTaskCount())
	}
	if app.taskManager.TotalTaskCount() != 1 {
		t.Fatalf("expected 1 total task, got %d", app.taskManager.TotalTaskCount())
	}

	prevent := app.beforeClose(context.Background())
	if prevent {
		t.Fatalf("expected beforeClose to return false (allow close) when only completed tasks exist, got true")
	}
}
