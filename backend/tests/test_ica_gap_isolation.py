import numpy as np

from app.scientific.contracts.preprocessing import ArtifactRemovalSpec, ScientificFilterSpec
from app.services.preprocessing.artifact_removal_preparation import prepare_broadband_ica_fit_matrix
from app.services.preprocessing.mapped_arrays import MappedArrays


def test_ica_fit_ignores_values_inside_rejected_gap():
    rng = np.random.default_rng(17)
    source = rng.normal(size=(4000, 4)) * 1e-6
    target = source.copy()
    target[1500:2000] = np.nan
    owner = MappedArrays()
    try:
        def prepare(values):
            with prepare_broadband_ica_fit_matrix(
                None, None, target=target, names=("Fp1", "Fp2", "C3", "C4"),
                sfreq=250, filters=ScientificFilterSpec(1, 40, 50),
                bad_spec=None, spec=ArtifactRemovalSpec(method="ica_infomax"),
                owner=owner, raw_source=values,
            ) as (fit, _, __):
                return np.array(fit)

        baseline = prepare(source)
        altered = source.copy()
        altered[1600, 0] += 0.005
        np.testing.assert_array_equal(baseline, prepare(altered))
    finally:
        owner.close()
