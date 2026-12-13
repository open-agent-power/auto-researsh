# UI Aesthetic Bootstrap Library (`assets/ui-references/`)

This directory holds curated, machine-readable aesthetic presets used during **project bootstrap and visual lock**. Rather than letting daily feature iterations freestyle colors, typography, or layout density, a human picks one preset at project start and freezes it into tokens and policy guards.

## Three-Step Visual Lock Workflow

1. **Bootstrap Pick**: Review `catalog.json` and the 3 preset folders (`preset.json`, `sources.json`, and `blocks/*.html` + `blocks/*.css`) to select the aesthetic archetype that matches the product's primary user workflow.
2. **Freeze Tokens (`freeze-ui`)**: Materialize W3C Design Tokens and CSS custom properties into the target app directory:
   ```bash
   python3 scripts/swe_vault.py freeze-ui 01-botanical-mist-workbench --out-dir frontend/src/theme
   ```
   This emits `design-tokens.json` (frozen W3C DTCG snapshot) and `design-tokens.css` (`:root { --... }`).
3. **Enforcer Lock**: Run mechanical validation and policy enforcement before accepting UI diffs:
   ```bash
   python3 scripts/swe_vault.py validate-assets
   python3 scripts/swe_vault.py enforce
   ```

## Reference Policy

- All external references in `sources.json` point to real, public design-system documentation and the W3C Design Tokens Format specification.
- `mobbin_links` is an explicit, empty user slot (`[]`) where project owners can paste verified Mobbin screen/flow URLs if they hold an active Mobbin subscription. Never fabricate placeholder Mobbin links.
- Reference blocks under `blocks/` consume **only** CSS custom properties defined in `tokens.json`, with explicit GPU-friendly transitions (never `transition: all`) and accessible focus states.
