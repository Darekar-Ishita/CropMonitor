# ML Methodology

## Unsupervised Multispectral Analysis

The current model uses four aligned Sentinel-2 reflectance bands:

- Blue
- Green
- Red
- Near infrared

Features are standardized with `StandardScaler`. K-Means groups similar pixels into spectral clusters. Isolation Forest identifies spectral anomalies with a reproducible random seed.

## Limitations

- There are no fabricated supervised labels.
- No disease or pest diagnosis is claimed.
- Adjacent pixels are spatially correlated.
- Field validation is required.
- K-Means and anomaly results describe spectral structure only.

## Hyperspectral Analysis

Authorized multi-band hyperspectral rasters may be uploaded for PCA and Isolation Forest analysis. Wavelength metadata and instrument calibration remain outside the current upload contract.
