package tasks

import (
	"context"
	"fmt"
	"sync"
	"time"

	"s3-explorer/internal/models"
)

// TaskJob est la fonction exécutée par une tâche en arrière-plan.
type TaskJob func(ctx context.Context, report func(detail string, progress float64, bytesDone, bytesTotal int64)) (string, error)

type Task struct {
	ID         string
	Label      string
	Detail     string
	Status     string // "running", "done", "error", "cancelled"
	Progress   float64
	BytesDone  int64
	BytesTotal int64
	Speed      int64
	ETA        int

	cancelFunc context.CancelFunc
	startTime  time.Time
	lastTime   time.Time
	lastBytes  int64
}

// Manager gère la file des tâches actives et passées.
type Manager struct {
	mu       sync.RWMutex
	tasks    []*Task
	onUpdate func(tasks []models.TaskInfo)
}

// NewManager crée un nouveau gestionnaire de tâches.
func NewManager(onUpdate func(tasks []models.TaskInfo)) *Manager {
	return &Manager{
		tasks:    make([]*Task, 0),
		onUpdate: onUpdate,
	}
}

// Submit lance une tâche dans une goroutine.
func (m *Manager) Submit(label string, job TaskJob) string {
	id := fmt.Sprintf("task_%d", time.Now().UnixNano())
	ctx, cancel := context.WithCancel(context.Background())

	t := &Task{
		ID:         id,
		Label:      label,
		Detail:     "En attente…",
		Status:     "running",
		Progress:   -1,
		cancelFunc: cancel,
		startTime:  time.Now(),
		lastTime:   time.Now(),
	}

	m.mu.Lock()
	m.tasks = append([]*Task{t}, m.tasks...)
	// Garder au maximum 30 tâches dans l'historique
	if len(m.tasks) > 30 {
		m.tasks = m.tasks[:30]
	}
	m.mu.Unlock()
	m.notify()

	go func() {
		defer cancel()
		t.Detail = "En cours…"
		m.notify()

		report := func(detail string, progress float64, bytesDone, bytesTotal int64) {
			m.mu.Lock()
			t.Detail = detail
			t.Progress = progress
			t.BytesDone = bytesDone
			t.BytesTotal = bytesTotal

			now := time.Now()
			elapsedSec := now.Sub(t.lastTime).Seconds()
			if elapsedSec >= 0.5 {
				bytesDelta := bytesDone - t.lastBytes
				if bytesDelta > 0 && elapsedSec > 0 {
					speed := int64(float64(bytesDelta) / elapsedSec)
					t.Speed = speed
					if speed > 0 && bytesTotal > bytesDone {
						t.ETA = int((bytesTotal - bytesDone) / speed)
					}
				}
				t.lastTime = now
				t.lastBytes = bytesDone
			}
			m.mu.Unlock()
			m.notify()
		}

		resultDetail, err := job(ctx, report)

		m.mu.Lock()
		if err != nil {
			if ctx.Err() != nil {
				t.Status = "cancelled"
				t.Detail = "Opération annulée"
			} else {
				t.Status = "error"
				t.Detail = err.Error()
			}
		} else {
			t.Status = "done"
			if resultDetail != "" {
				t.Detail = resultDetail
			} else {
				t.Detail = "Terminé"
			}
			t.Progress = 1.0
		}
		t.Speed = 0
		t.ETA = 0
		m.mu.Unlock()
		m.notify()
	}()

	return id
}

// CancelTask interrompt une tâche en cours d'exécution.
func (m *Manager) CancelTask(id string) {
	m.mu.RLock()
	for _, t := range m.tasks {
		if t.ID == id && t.Status == "running" {
			if t.cancelFunc != nil {
				t.cancelFunc()
			}
			break
		}
	}
	m.mu.RUnlock()
}

// CancelAll interrompt toutes les tâches en cours d'exécution.
func (m *Manager) CancelAll() {
	m.mu.RLock()
	defer m.mu.RUnlock()
	for _, t := range m.tasks {
		if t.Status == "running" && t.cancelFunc != nil {
			t.cancelFunc()
		}
	}
}

// RunningTaskCount retourne le nombre de tâches en cours d'exécution.
func (m *Manager) RunningTaskCount() int {
	m.mu.RLock()
	defer m.mu.RUnlock()
	count := 0
	for _, t := range m.tasks {
		if t.Status == "running" {
			count++
		}
	}
	return count
}

// TotalTaskCount retourne le nombre total de tâches dans la liste.
func (m *Manager) TotalTaskCount() int {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return len(m.tasks)
}

// ClearFinished supprime les tâches terminées, en erreur ou annulées.
func (m *Manager) ClearFinished() {
	m.mu.Lock()
	var active []*Task
	for _, t := range m.tasks {
		if t.Status == "running" {
			active = append(active, t)
		}
	}
	m.tasks = active
	m.mu.Unlock()
	m.notify()
}

// GetTasksInfo retourne l'état actuel de toutes les tâches.
func (m *Manager) GetTasksInfo() []models.TaskInfo {
	m.mu.RLock()
	defer m.mu.RUnlock()

	infos := make([]models.TaskInfo, len(m.tasks))
	for i, t := range m.tasks {
		infos[i] = models.TaskInfo{
			ID:         t.ID,
			Label:      t.Label,
			Detail:     t.Detail,
			Status:     t.Status,
			Progress:   t.Progress,
			BytesDone:  t.BytesDone,
			BytesTotal: t.BytesTotal,
			Speed:      t.Speed,
			ETA:        t.ETA,
		}
	}
	return infos
}

func (m *Manager) notify() {
	if m.onUpdate != nil {
		m.onUpdate(m.GetTasksInfo())
	}
}
