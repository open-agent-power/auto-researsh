"""Time the same pinned NumPy benchmark functions in a selected wheel environment."""

import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from importlib.metadata import version
import json
from math import isclose, isfinite
import os
from pathlib import Path
from statistics import median
import sys


BENCH_COMMIT = "c3d60fc8393f3ca3306b8ce8b6453d43737e3d90"
COMMITS = {"2.2.6": "2b686f659642080e2fc708719385de6e8be0955f", "2.3.5": BENCH_COMMIT}
BENCHMARKS = ["bench_core.Core.time_arange_100", "bench_ufunc.Broadcast.time_broadcast"]
HASHES = {
    "__init__.py": "3f7d8d81ace90f5bcde91954960a54ad49b119b6f1c39047f068485b855a7920",
    "bench_core.py": "f220ccdafac387382d8707de3dd91b65cabe9aa6593f9a46d45c322f416795c0",
    "bench_ufunc.py": "9ad003277d760c40169d467f8b5e6bd51a39b93d2bc909d00bbf87df4804b1b4",
    "common.py": "5ca092eb070cdd9056a8e13ce3b7ba1163ea0cde62aac6d20104bb633cec0069",
}
ATTRIBUTES = {"rounds": 3, "repeat": 5, "sample_time": 0.1}
CALLS = dict(zip(BENCHMARKS, (10000, 5)))
BLOCKS = (("repeat-1-old", "2.2.6"), ("repeat-2-new", "2.3.5"),
          ("repeat-3-new", "2.3.5"), ("repeat-4-old", "2.2.6"))


def run(root, output, quick):
    from asv.commands.run import Run
    from asv.config import Config
    from asv.machine import Machine, MachineCollection
    import numpy as np

    commit = COMMITS.get(np.__version__)
    if not commit or np.version.git_revision != commit or version("asv") != "0.6.5":
        raise RuntimeError("Start ASV in one of the two pinned NumPy wheel environments.")
    benchmarks = root / "upstream" / "benchmarks"
    for filename, digest in HASHES.items():
        if sha256((benchmarks / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"The upstream benchmark source changed: {filename}")
    output.mkdir(parents=True)
    identity = {"benchmark_commit": BENCH_COMMIT, "benchmark_sha256": HASHES, "benchmarks": BENCHMARKS,
                "numpy_version": np.__version__, "numpy_commit": commit, "asv_version": version("asv"),
                "python": sys.version.split()[0], "attributes": ATTRIBUTES, "calls_per_sample": CALLS, "quick": quick}
    (output / "identity.json").write_text(json.dumps(identity, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    conf = Config()
    conf.project = "numpy"
    conf.environment_type, conf.pythons = "existing", ["same"]
    conf.repo, conf.dvcs = str(root / "revision.git"), "git"
    conf.branches = [f"refs/tags/v{np.__version__}"]
    conf.benchmark_dir, conf.results_dir = str(benchmarks), str(output / "results")
    conf.env_dir = str(output / "env")
    machine_file = str(output / "asv-machine.json")
    machine_name = "ict-local"
    MachineCollection.save(machine_name, {**Machine.get_defaults(), "machine": machine_name}, _path=machine_file)
    os.environ.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    for benchmark, calls in CALLS.items():
        status = Run.run(conf, env_spec=["existing:same"], set_commit_hash=commit,
                         bench=[benchmark.replace(".", r"\.") + "$"],
                         attribute={**ATTRIBUTES, "number": calls},
                         quick=quick, dry_run=quick, pull=False, record_samples=True, launch_method="spawn",
                         machine=machine_name, _machine_file=machine_file, show_stderr=True)
        if status:
            return status
    return 0


def summarize(root, output):
    blocks = []
    for name, target in BLOCKS:
        path = root / name
        identity = json.loads((path / "identity.json").read_bytes())
        if (identity["numpy_version"] != target or identity["benchmark_sha256"] != HASHES
                or identity["calls_per_sample"] != CALLS or identity["attributes"] != ATTRIBUTES
                or identity["quick"] or identity["asv_version"] != "0.6.5"):
            raise ValueError(f"The timing protocol differs in {name}.")
        result, = [json.loads(p.read_bytes()) for p in (path / "results" / "ict-local").glob(f"{COMMITS[target][:8]}-*.json")]
        if result["commit_hash"] != COMMITS[target] or set(result["results"]) != set(BENCHMARKS):
            raise ValueError(f"The saved benchmark or wheel identity differs in {name}.")
        medians = {}
        for benchmark, row in result["results"].items():
            values = dict(zip(result["result_columns"], row))
            samples, = values["samples"]
            centre = median(samples)
            if (values["stats_number"] != [CALLS[benchmark]] or len(samples) != 15
                    or not all(isfinite(sample) and sample > 0 for sample in samples)
                    or not isclose(values["result"][0], centre, rel_tol=1e-12)):
                raise RuntimeError(f"Saved timing samples differ from the protocol: {name}/{benchmark}")
            medians[benchmark] = centre
        blocks.append({"block": name, "numpy_version": target, "medians_seconds": medians})

    outcomes = {}
    for benchmark in BENCHMARKS:
        a, b, c, d = (item["medians_seconds"][benchmark] for item in blocks)
        ratios = [b / a, c / d]
        outcomes[benchmark] = {"new_over_old_ratios_by_block_pair": ratios,
                               "repeat_direction_agrees": (ratios[0] > 1) == (ratios[1] > 1)}
    with output.open("x", encoding="utf-8") as stream:
        json.dump({"blocks": blocks, "outcomes": outcomes}, stream, indent=2)
        stream.write("\n")


def compare_with_asv(root, output):
    from asv.commands.compare import Compare
    from asv.config import Config
    from asv.results import Results

    def prepared(index):
        name, target = BLOCKS[index]
        results_dir = root / name / "results"
        identity = json.loads((root / name / "identity.json").read_bytes())
        path, = (results_dir / "ict-local").glob(f"{COMMITS[target][:8]}-*.json")
        result = Results.load(str(path), machine_name="ict-local")
        if (result.commit_hash != COMMITS[target] or set(result.get_all_result_keys()) != set(BENCHMARKS)
                or identity["benchmark_sha256"] != HASHES or identity["python"] != "3.12.13"):
            raise ValueError(f"Unexpected wheel or benchmark identity in {name}.")
        return results_dir, result

    def entries(result, normalize_version):
        for key in BENCHMARKS:
            params = result.get_result_params(key)
            tag = result.benchmark_version[key]
            if (normalize_version and key == "bench_ufunc.Broadcast.time_broadcast"
                    and tag.startswith("<module 'packaging.version' from ")):
                # This source imports packaging.version by name. ASV mistakes the
                # imported, path-dependent module repr for a benchmark version.
                tag = HASHES["bench_ufunc.py"]
            yield (key, params, result.get_result_value(key, params), result.get_result_stats(key, params),
                   result.get_result_samples(key, params), tag,
                   "ict-local", "python-3.12.13")

    with output.open("x", encoding="utf-8") as stream, redirect_stdout(stream):
        for old, new in ((0, 1), (3, 2)):
            directory, baseline = prepared(old)
            _, current = prepared(new)
            conf = Config()
            conf.results_dir = str(directory)
            for normalize_version in (False, True):
                label = "verified source revision" if normalize_version else "original ASV benchmark metadata"
                print(f"Comparison: {BLOCKS[old][0]} -> {BLOCKS[new][0]} using {label}")
                Compare.print_table(conf, baseline.commit_hash, current.commit_hash, factor=1.1, split=True,
                                    resultset_1=entries(baseline, normalize_version),
                                    resultset_2=entries(current, normalize_version),
                                    use_stats=True, only_changed=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--quick", action="store_true")
    mode.add_argument("--summarize", action="store_true")
    mode.add_argument("--asv-compare", action="store_true")
    args = parser.parse_args()
    if args.summarize:
        summarize(args.root, args.output)
    elif args.asv_compare:
        compare_with_asv(args.root, args.output)
    else:
        raise SystemExit(run(args.root.resolve(), args.output.resolve(), args.quick))
