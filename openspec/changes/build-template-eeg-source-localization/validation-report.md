# 阶段 3 源定位独立仿真与几何门禁验证报告

- **总体结论**：`PASSED (仿真矩阵通过；仍待代码固定摘要与许可审核)`
- **算法 / 模型**：`source-localization-v1` / `fsaverage-ico5-bem3-sloreta-v1` (MNE `1.13.2`)
- **冻结逆解**：`sLORETA` (`loose=0.2, depth=0.8, snr=3.0`)
- **验证代码基线**：`e3016fab671bfbf70fcaea7365f7cf56615dc0e7`（工作树修改：`True`）
- **运行时**：Python `3.12.0` / NumPy `2.5.5` / MNE `1.13.2`
- **验证代码 SHA-256**：
  - `backend/scripts/run_source_localization_validation.py`: `3aedaefc7e7e3bd26bfeac420cd15142ce47a80d23571af04dd6884e81561bfe`
  - `backend/scripts/source_localization_validation_sim.py`: `47aab3dfdc97daed24e96d7d2e9db3f49f8049b1bc6976019563c5ebbc5ddf70`
  - `backend/scripts/source_localization_validation_report.py`: `25ad8f1c6f982fcc94a64db238b1b44d841ce8d575a337e228345ab12429d0b5`
  - `backend/app/scientific/primitives/source_forward_inverse.py`: `e59c2333351eb4b4be5daa4fbc5769210eb98ef3b6aaae7cc01b4997947f323a`
  - `backend/app/scientific/primitives/source_geometry.py`: `ffce3cca8bca20e5821c98c772b20ce7ee43b888005dcf1c7e3efa9e5c3dfdfd`
  - `backend/app/scientific/primitives/source_model_approval.py`: `9e91e2337e326bdd3c259194a928f09f9b2697de0ef8048f454adeebd4bf7f33`

## 数学不变量
- 投影一致性误差：`1.137e-13`
- 等价 REF/AVG 不变性误差：`1.364e-12`
- 通道顺序置换不变性误差：`0.000e+00`

## dSPM vs sLORETA 标定对照（名义浅层 SNR=5）
| 方法配置 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) |
|---|---:|---:|---:|
| dSPM_loose0.0 | 93.3% | 44.07 | 49.12 |
| dSPM_loose0.2 | 88.3% | 44.24 | 49.44 |
| dSPM_loose1.0 | 95.0% | 48.40 | 51.02 |
| sLORETA_loose0.0 | 100.0% | 0.00 | 0.00 |
| sLORETA_loose0.2 | 100.0% | 0.00 | 10.16 |
| sLORETA_loose1.0 | 93.3% | 24.13 | 36.37 |

## 验证覆盖范围
- Profile：`source-localization-validation-v4`；随机种子数：`3`（`[20261215, 20261216, 20261217]`）；独立源位置数：`30`。
- 解析球基准使用脑脊液、脑、颅骨和头皮四层；它与三层 BEM 是不同的独立正向模型。
- **注意**：即使仿真矩阵全部通过，生产门禁仍受 `source_model_approval.py` 代码固定摘要与第三方数据再分发审核控制。

## 噪声协方差策略对照（SNR=5）
| 条件 | 试验数 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) | 空间扩散 SD 中位数 (mm) | 失败率 |
|---|---:|---:|---:|---:|---:|---:|
| ad_hoc_diagonal | 60 | 100.0% | 0.00 | 10.16 | 54.09 | 0.0% |
| empirical_shrunk | 60 | 100.0% | 0.00 | 10.16 | 54.18 | 0.0% |

## 源方向扫描（法向 / 45° 斜向 / 切向, SNR=5）
| 条件 | 试验数 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) | 空间扩散 SD 中位数 (mm) | 失败率 |
|---|---:|---:|---:|---:|---:|---:|
| normal | 90 | 100.0% | 0.00 | 10.90 | 53.11 | 0.0% |
| oblique_45 | 90 | 100.0% | 10.42 | 24.69 | 54.35 | 0.0% |
| tangential | 90 | 100.0% | 13.13 | 24.33 | 53.11 | 0.0% |

## 三层 BEM 颅骨电导率扰动（0.0042 / 0.0100 S/m, SNR=5）
| 条件 | 试验数 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) | 空间扩散 SD 中位数 (mm) | 失败率 |
|---|---:|---:|---:|---:|---:|---:|
| bem_sigma_0.0042 | 90 | 100.0% | 0.00 | 11.85 | 54.48 | 0.0% |
| bem_sigma_0.0100 | 90 | 100.0% | 0.00 | 15.07 | 51.63 | 0.0% |

## 独立四层解析球颅骨电导率扫描（0.0042 / 0.0060 / 0.0100 S/m）
| 条件 | 试验数 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) | 空间扩散 SD 中位数 (mm) | 失败率 |
|---|---:|---:|---:|---:|---:|---:|
| sphere_sigma_0.0042 | 90 | 100.0% | 16.48 | 26.67 | 54.37 | 0.0% |
| sphere_sigma_0.0060 | 90 | 100.0% | 15.85 | 27.28 | 53.00 | 0.0% |
| sphere_sigma_0.0100 | 90 | 100.0% | 15.50 | 27.50 | 51.41 | 0.0% |

## 已知偶极子与独立解析球基准结果（冻结 sLORETA）
| 条件 | 试验数 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) | 空间扩散 SD 中位数 (mm) | 失败率 |
|---|---:|---:|---:|---:|---:|---:|
| nominal_all_snr5 | 90 | 100.0% | 0.00 | 10.90 | 53.11 | 0.0% |
| nominal_superficial_snr5 | 60 | 100.0% | 0.00 | 10.16 | 54.09 | 0.0% |
| nominal_deep_snr5 | 30 | 100.0% | 0.00 | 15.34 | 50.98 | 0.0% |
| nominal_all_snr10 | 90 | 100.0% | 0.00 | 11.13 | 50.19 | 0.0% |
| low_snr3 | 90 | 100.0% | 0.00 | 10.03 | 58.51 | 0.0% |
| jitter_5mm_snr5 | 90 | 100.0% | 0.00 | 17.70 | 53.40 | 0.0% |
| independent_four_layer_sphere_sigma0042_snr5 | 90 | 100.0% | 16.48 | 26.67 | 54.37 | 0.0% |
| combined_sphere_jitter_low_snr3 | 90 | 100.0% | 18.55 | 27.90 | 59.18 | 0.0% |

## 门槛逐项判定
- `projection_consistency`: `PASS`
- `permutation_invariance`: `PASS`
- `ref_avg_equivalence`: `PASS`
- `nominal_snr5_dle_median`: `PASS`
- `nominal_snr5_dle_p90`: `PASS`
- `nominal_snr5_hemi_acc`: `PASS`
- `nominal_snr5_failures`: `PASS`
- `jitter_5mm_dle_median`: `PASS`
- `jitter_5mm_hemi_acc`: `PASS`
- `low_snr3_dle_median`: `PASS`
- `sphere_hemi_acc`: `PASS`
- `sphere_dle_median`: `PASS`
- `sphere_sd_median`: `PASS`
- `sphere_failures`: `PASS`
- `bem_skull_conductivity_dle_median`: `PASS`
- `bem_skull_conductivity_hemi_acc`: `PASS`
