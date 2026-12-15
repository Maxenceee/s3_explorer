package tasks

import (
	"context"
	"testing"
	"time"

	"s3-explorer/internal/models"
)

func TestTaskManagerCountsAndLifecycle(t *testing.T) {
	mgr := NewManager(func(tasks []models.TaskInfo) {})

	if mgr.TotalTaskCount() != 0 {
		t.Fatalf("expected 0 total tasks, got %d", mgr.TotalTaskCount())
	}
	if mgr.RunningTaskCount() != 0 {
		t.Fatalf("expected 0 running tasks, got %d", mgr.RunningTaskCount())
	}

	started := make(chan struct{})
	finish := make(chan struct{})

	// Submit running task
	mgr.Submit("Test Running Task", func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		close(started)
		select {
		case <-finish:
			return "OK", nil
		case <-ctx.Done():
			return "", ctx.Err()
		}
	})

	<-started
	time.Sleep(20 * time.Millisecond)

	if mgr.TotalTaskCount() != 1 {
		t.Errorf("expected 1 total task, got %d", mgr.TotalTaskCount())
	}
	if mgr.RunningTaskCount() != 1 {
		t.Errorf("expected 1 running task, got %d", mgr.RunningTaskCount())
	}

	// Submit instant task
	mgr.Submit("Instant Task", func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		return "Done", nil
	})

	time.Sleep(30 * time.Millisecond)
	if mgr.TotalTaskCount() != 2 {
		t.Errorf("expected 2 total tasks, got %d", mgr.TotalTaskCount())
	}
	if mgr.RunningTaskCount() != 1 {
		t.Errorf("expected 1 running task, got %d", mgr.RunningTaskCount())
	}

	// Cancel all
	mgr.CancelAll()
	time.Sleep(30 * time.Millisecond)

	if mgr.RunningTaskCount() != 0 {
		t.Errorf("expected 0 running tasks after CancelAll, got %d", mgr.RunningTaskCount())
	}
	if mgr.TotalTaskCount() != 2 {
		t.Errorf("expected 2 tasks in history, got %d", mgr.TotalTaskCount())
	}

	// Clear finished
	mgr.ClearFinished()
	if mgr.TotalTaskCount() != 0 {
		t.Errorf("expected 0 tasks after ClearFinished, got %d", mgr.TotalTaskCount())
	}
}
