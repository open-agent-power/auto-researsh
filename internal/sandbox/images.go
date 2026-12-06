package sandbox

import (
	"fmt"
	"path/filepath"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

var stackDockerfiles = map[string]string{
	"python":          "python.Dockerfile",
	"go":              "go.Dockerfile",
	"node-playwright": "node-playwright.Dockerfile",
}

// SharedBaseImages returns the 3 canonical shared Docker base images aligned with domain.SharedSWEImages.
func SharedBaseImages() []domain.SharedImageSpec {
	return domain.SharedSWEImages()
}

// NormalizeStack maps task language or stack aliases onto one of the 3 shared base stacks.
func NormalizeStack(langOrStack string) (string, error) {
	switch strings.ToLower(strings.TrimSpace(langOrStack)) {
	case "python", "py":
		return "python", nil
	case "go", "golang":
		return "go", nil
	case "node-playwright", "node", "javascript", "js", "typescript", "ts", "playwright":
		return "node-playwright", nil
	default:
		return "", fmt.Errorf("unsupported sandbox stack %q (expected python|go|node-playwright)", langOrStack)
	}
}

// ImageForLanguage resolves a task language or stack name to its SharedImageSpec.
func ImageForLanguage(langOrStack string) (domain.SharedImageSpec, error) {
	stack, err := NormalizeStack(langOrStack)
	if err != nil {
		return domain.SharedImageSpec{}, err
	}
	for _, spec := range SharedBaseImages() {
		if spec.Stack == stack {
			return spec, nil
		}
	}
	return domain.SharedImageSpec{}, fmt.Errorf("no shared Docker base image registered for stack %q", stack)
}

// DockerfilePathForStack returns `<repoRoot>/docker/<stack>.Dockerfile` for one of the 3 shared stacks.
func DockerfilePathForStack(repoRoot, langOrStack string) (string, error) {
	stack, err := NormalizeStack(langOrStack)
	if err != nil {
		return "", err
	}
	rel, ok := stackDockerfiles[stack]
	if !ok {
		return "", fmt.Errorf("no Dockerfile mapped for stack %q", stack)
	}
	if strings.TrimSpace(repoRoot) == "" {
		repoRoot = "."
	}
	return filepath.Join(repoRoot, "docker", rel), nil
}

// BuildArgs constructs the canonical `docker build` argv for a SharedImageSpec.
func BuildArgs(spec domain.SharedImageSpec, dockerfilePath, contextDir string) ([]string, error) {
	if strings.TrimSpace(spec.ImageRef) == "" {
		return nil, ErrInvalidDockerImage
	}
	if strings.TrimSpace(dockerfilePath) == "" || strings.TrimSpace(contextDir) == "" {
		return nil, fmt.Errorf("dockerfilePath and contextDir are required")
	}
	return []string{
		"build",
		"--network=default",
		"-t", spec.ImageRef,
		"-f", dockerfilePath,
		contextDir,
	}, nil
}
