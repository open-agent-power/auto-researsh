// Command ar-aci starts the local loopback ACI HTTP + MCP gateway server for Python inner-loop workers.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func splitCSV(s string) []string {
	var out []string
	for _, part := range strings.Split(s, ",") {
		if trimmed := strings.TrimSpace(part); trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}

func main() {
	addr := flag.String("addr", "127.0.0.1:0", "loopback listen address")
	workspace := flag.String("workspace", "", "target Git workspace root")
	storeDir := flag.String("store-dir", "", "durable event/ledger store directory")
	runID := flag.String("run-id", "", "run identifier")
	baseRef := flag.String("base-ref", "HEAD", "baseline Git commit/ref for diff & HARD_RESET")
	budgetUSD := flag.Float64("budget-usd", 0.50, "hard USD budget ceiling")
	ownedCSV := flag.String("owned-paths", "", "comma-separated owned_paths write lock")
	cmdsCSV := flag.String("allowed-commands", "python,python3,pytest,go,git", "comma-separated allowed executables")
	toolsCSV := flag.String("allowed-tools", "read_file,search_code", "comma-separated initial allowed ACI tools")
	maxDiff := flag.Int("max-unverified-lines", 120, "SG3 max unverified diff lines")
	resetThreshold := flag.Int("reset-threshold", 2, "consecutive repair failures before HARD_RESET")
	maxReadLines := flag.Int("max-read-lines", 200, "max lines per read_file window")
	timeoutSec := flag.Int("command-timeout-sec", 60, "subprocess timeout in seconds")
	flag.Parse()

	if *workspace == "" || *storeDir == "" || *runID == "" {
		fmt.Fprintln(os.Stderr, "error: --workspace, --store-dir, and --run-id are required")
		os.Exit(2)
	}

	st, err := store.OpenFileStore(*storeDir, *budgetUSD)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error opening store: %v\n", err)
		os.Exit(1)
	}

	allowedTools := make(map[string]bool)
	for _, t := range splitCSV(*toolsCSV) {
		allowedTools[t] = true
	}
	ownedPaths := splitCSV(*ownedCSV)
	allowedCmds := splitCSV(*cmdsCSV)

	gw, err := aci.NewGateway(aci.Policy{
		WorkspaceRoot:   *workspace,
		RunID:           *runID,
		AllowedTools:    allowedTools,
		OwnedPaths:      ownedPaths,
		AllowedCommands: allowedCmds,
		CommandTimeout:  time.Duration(*timeoutSec) * time.Second,
		MaxReadLines:    *maxReadLines,
	}, st)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error creating gateway: %v\n", err)
		os.Exit(1)
	}

	srv, err := aci.NewServer(aci.ServerConfig{
		Gateway: gw,
		Store:   st,
		StopGates: stopgates.Config{
			OwnedPaths:             ownedPaths,
			MaxUnverifiedLines:     *maxDiff,
			AllowTestModifications: false,
		},
		ResetTracker: stopgates.NewResetTracker(*resetThreshold),
		BaseRef:      *baseRef,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error creating server: %v\n", err)
		os.Exit(1)
	}

	url, shutdown, err := srv.StartLoopback(*addr)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error starting listener: %v\n", err)
		os.Exit(1)
	}

	ready := map[string]any{
		"ok":         true,
		"listen_url": url,
		"mcp_url":    url + "/mcp",
		"run_id":     *runID,
	}
	b, _ := json.Marshal(ready)
	fmt.Println(string(b))

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, os.Interrupt, syscall.SIGTERM)
	<-sigCh

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_ = shutdown(ctx)
}
