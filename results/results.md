| System | Scenario | EER | FRR @ FAR 1% | AUC | d' |
|---|---|---|---|---|---|
| Face (LBP+HOG) | unmasked | 14.53 ± 0.84% | 55.92 ± 3.61% | 0.930 ± 0.005 | 2.174 ± 0.058 |
| Face (LBP+HOG) | masked probe | 15.40 ± 0.68% | 60.51 ± 4.32% | 0.922 ± 0.005 | 2.074 ± 0.054 |
| Face (DINOv2) | unmasked | 14.12 ± 0.53% | 58.16 ± 1.44% | 0.931 ± 0.003 | 2.229 ± 0.045 |
| Face (DINOv2) | masked probe | 16.78 ± 0.61% | 68.80 ± 2.26% | 0.908 ± 0.003 | 1.952 ± 0.035 |
| Face (Fusion) | unmasked | 11.08 ± 0.32% | 45.98 ± 1.61% | 0.955 ± 0.002 | 2.566 ± 0.054 |
| Face (Fusion) | masked probe | 12.29 ± 0.49% | 52.41 ± 2.37% | 0.945 ± 0.002 | 2.383 ± 0.040 |
| Face (Fusion, no mask training) | unmasked | 11.23 ± 1.02% | 45.63 ± 3.03% | 0.955 ± 0.006 | 2.586 ± 0.135 |
| Face (Fusion, no mask training) | masked probe | 29.87 ± 2.94% | 86.26 ± 3.79% | 0.769 ± 0.030 | 1.040 ± 0.125 |
| Periocular (LBP+HOG) | unmasked | 15.93 ± 0.75% | 60.52 ± 3.57% | 0.919 ± 0.005 | 2.049 ± 0.055 |
| Periocular (LBP+HOG) | masked probe | 15.81 ± 0.60% | 60.86 ± 3.71% | 0.920 ± 0.004 | 2.052 ± 0.047 |
| Periocular (DINOv2) | unmasked | 14.73 ± 1.38% | 61.67 ± 3.30% | 0.923 ± 0.010 | 2.118 ± 0.123 |
| Periocular (DINOv2) | masked probe | 15.86 ± 0.89% | 64.78 ± 2.66% | 0.914 ± 0.008 | 2.018 ± 0.089 |
| Periocular (Fusion) | unmasked | 11.71 ± 0.68% | 48.73 ± 4.08% | 0.948 ± 0.006 | 2.458 ± 0.117 |
| Periocular (Fusion) | masked probe | 12.37 ± 0.79% | 50.37 ± 3.79% | 0.946 ± 0.005 | 2.413 ± 0.094 |
| Periocular (Fusion, no mask training) | unmasked | 13.85 ± 1.28% | 53.22 ± 2.55% | 0.936 ± 0.008 | 2.279 ± 0.118 |
| Periocular (Fusion, no mask training) | masked probe | 15.73 ± 1.24% | 57.50 ± 4.73% | 0.920 ± 0.011 | 2.085 ± 0.130 |

| Template scenario | EER | FRR @ FAR 1% |
|---|---|---|
| Unprotected embedding (cosine) | 12.24 ± 0.89% | 50.25 ± 3.16% |
| BioHash, impostor uses own key | 3.45 ± 0.70% | 4.33 ± 0.66% |
| BioHash, impostor has STOLEN key | 12.48 ± 1.22% | 51.58 ± 3.21% |
| Old vs reissued template (same person) | 3.58 ± 0.67% | 4.37 ± 0.64% |

Deployment threshold (stolen-key FAR 1%): 0.6914, FRR at that threshold on LFW: 48.12%
Mean similarity, same person after revocation: 0.502 (impostor mean 0.500)
