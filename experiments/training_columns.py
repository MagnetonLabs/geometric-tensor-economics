"""Audit the training design of the frozen GTE comparison, without evaluation data."""

import argparse
import json
import sys

import numpy as np
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from experiments import v2_study as protocol
from gte_ade.v2 import panel, predict, study, value


def block(prior, extra, transform):
    """Partition standardized squared column norms between projection and residual."""
    if (
        prior.ndim != 2
        or extra.ndim != 2
        or len(prior) != len(extra)
        or len(extra) == 0
        or extra.shape[1] == 0
        or not np.isfinite(extra).all()
        or not np.isfinite(prior).all()
    ):
        raise ValueError("Need aligned, finite training arrays")
    z = StandardScaler().fit_transform(extra)
    X = np.column_stack((np.ones(len(z)), prior))
    fitted = X @ np.linalg.lstsq(X, z, rcond=predict.RCOND)[0]
    error = z - fitted
    total = np.sum(z**2)
    if transform is None:
        used = np.empty((len(z), 0))
        chosen = []
    else:
        chosen = list(transform.selected)
        used = transform.transform(prior, extra)
        if not np.allclose(error[:, chosen], used, atol=1e-9, rtol=1e-8):
            raise ValueError("Different fitted residuals")
    if (
        list(predict._independent_columns(error, predict.MIN_RMS * np.sqrt(len(z))))
        != chosen
    ):
        raise ValueError("Selection differs from the fitted map")
    kept = float(np.sum(used**2))
    residual = float(np.sum(error**2))
    if not np.isfinite([residual, total, kept]).all():
        raise ValueError("Unusable squared norms")
    if kept > residual + 1e-8 * total or residual > (1 + 1e-8) * total:
        raise ValueError("Invalid residual decomposition")
    return dict(
        columns=z.shape[1],
        nonconstant=int(np.sum(np.ptp(extra, axis=0) > 0)),
        kept=len(chosen),
        residual_share=residual / float(total) if total else None,
        retained_share=kept / float(total) if total else None,
    ), np.column_stack((prior, used))


def describe(data, end, h, expected):
    """Use the exact row mask and transformations fitted before the forecast fold."""
    model = study.train(data, end, h)
    if protocol.digest_json(model.metadata()) != protocol.digest_json(expected):
        raise ValueError("Training state differs from the published fit")
    inputs, _ = value.training_inputs(
        data.base.iloc[:end],
        data.distances.iloc[:end],
        h,
        data.changes(h)[: end - h].copy(),
    )
    groups = value.views(inputs.base)
    added = inputs.grouped()
    rows = value._eligible(inputs)[: end - h] & np.isfinite(
        data.outcome("consensus", h)[: end - h]
    )
    n = int(rows.sum())
    fits = model.cells["consensus"]
    if n != fits.n:
        raise ValueError("Different estimation sample")

    def select(frame):
        return frame.to_numpy(dtype=float)[: end - h][rows]

    def sequential(base, g, t, gm, tm):
        first, extended = block(base, select(g), gm)
        second, _ = block(extended, select(t), tm)
        return dict(base=base.shape[1], geometry=first, interaction=second)

    maps = model.main["consensus"]._transform
    primary = maps.scaler.transform(select(inputs.base))
    full = sequential(
        primary, inputs.geometry, inputs.tensor, maps.geometry, maps.joint
    )
    # Rows s with s+h < WARMUP supply the first downstream row.
    bound = value.WARMUP - h
    mature = np.isfinite(data.base.iloc[:bound].to_numpy(dtype=float)).all(axis=1)
    mature &= np.isfinite(data.changes(h)[:bound]).all(axis=1)
    out = dict(
        training_end=end,
        observations=n,
        full=full,
        warmup_end=value.WARMUP,
        mature_before_first_row=int(mature.sum()),
    )
    for k in ("B", "D"):
        prior, gm, tm, _ = fits.advanced[k]
        base = fits.simple[prior][0].transform(select(groups[prior]))
        out[k] = sequential(base, *added[k], gm, tm)
    return out


def run(campaign):
    folder, seal = protocol._verify(campaign)
    dev = json.loads((folder / "development.json").read_bytes())
    if protocol.digest_json(dev) != seal["development_result_sha256"]:
        raise ValueError("Expected matching development record")
    path = protocol.tape(seal["development"])
    data = panel.replay(path, limit=study.DEVELOPMENT)
    if (
        protocol.digest(path) != seal["development_tape_sha256"]
        or len(data) != study.DEVELOPMENT
    ):
        raise ValueError("Changed development recording")
    result = dict(
        run=campaign,
        seal_sha256=protocol.digest_json(seal),
        schema=1,
        scope="Development only. Consensus training rows. Fractions of standardized block sum of squares.",
        horizons={},
    )
    with threadpool_limits(limits=1):
        for h in panel.HORIZONS:
            entries = [(f["start"], f["horizons"][str(h)]["fit"]) for f in dev["folds"]]
            entries.append((len(data), dev["fitted"][str(h)]))
            result["horizons"][str(h)] = [
                describe(data, end, h, metadata) for end, metadata in entries
            ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    output = run(opts.run)
    encoded = (
        json.dumps(output, allow_nan=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    if opts.check:
        if (
            protocol.REPORT / opts.run / "development-columns.json"
        ).read_bytes() != encoded:
            parser.error("Different development diagnostics")
        print("All projection diagnostics agree.")
    else:
        sys.stdout.buffer.write(encoded)


if __name__ == "__main__":
    main()
