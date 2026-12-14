package flags

import (
	"crypto/sha256"
	"encoding/binary"
	"fmt"
)

type FlagRule struct {
	FlagKey        string
	Enabled        bool
	RolloutPercent int
	KillSwitch     bool
	Version        int
}

type EvaluationResult struct {
	FlagKey   string
	Enabled   bool
	Variant   string
	BucketBPS uint32
	Version   int
	Reason    string
}

// DeterministicBucketBPS hashes (flagKey, tenantID, subjectID) with SHA-256 into [0, 9999].
func DeterministicBucketBPS(flagKey, tenantID, subjectID string) uint32 {
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s|%s|%s", flagKey, tenantID, subjectID)))
	val := binary.BigEndian.Uint32(sum[:4])
	return val % 10000
}

// EvaluateDeterministic enforces kill-switch priority before percentage bucketing.
func EvaluateDeterministic(rule FlagRule, tenantID, subjectID string) EvaluationResult {
	if rule.KillSwitch || !rule.Enabled {
		return EvaluationResult{
			FlagKey: rule.FlagKey,
			Enabled: false,
			Variant: "control",
			Version: rule.Version,
			Reason:  "kill_switch_or_disabled",
		}
	}
	bucket := DeterministicBucketBPS(rule.FlagKey, tenantID, subjectID)
	threshold := uint32(rule.RolloutPercent) * 100
	if rule.RolloutPercent <= 0 || bucket >= threshold {
		return EvaluationResult{
			FlagKey:   rule.FlagKey,
			Enabled:   false,
			Variant:   "control",
			BucketBPS: bucket,
			Version:   rule.Version,
			Reason:    "outside_rollout_bps",
		}
	}
	return EvaluationResult{
		FlagKey:   rule.FlagKey,
		Enabled:   true,
		Variant:   "treatment",
		BucketBPS: bucket,
		Version:   rule.Version,
		Reason:    "rollout_bucket_match",
	}
}
