# Data Processing

## Scientific Data

Scientific raster arrays are float32 arrays with nodata represented by `NaN`. Raster scale and offset metadata from Earth Search assets are applied before vegetation-index calculations.

## Raster Storage

Generated rasters are stored below `data/rasters/<run-id>/`. Database records store metadata and result paths rather than raster pixels.

## Processing Workflow

1. Resolve an Earth Search STAC asset.
2. Open the Cloud-Optimized GeoTIFF.
3. Transform the farm geometry into the raster CRS.
4. Clip and mask the farm area.
5. Align bands to a common projected grid.
6. Apply index formulas.
7. Exclude nodata and invalid denominators.
8. Write scientific output and separate visualization output.

## Prohibited Interpretation

NDVI and related indices describe vegetation condition and spectral patterns. They do not confirm crop disease, pests, nutrient deficiency, soil moisture, or yield.
