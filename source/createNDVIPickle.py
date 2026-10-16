import numpy as np
import rasterio
from sklearn.neural_network import MLPClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report
import pickle

# --------------------------------------------------
# Read Sentinel-2 Red and NIR bands
# --------------------------------------------------

red_file = "B04.tif"   # Red
nir_file = "B08.tif"   # NIR

with rasterio.open(red_file) as src:
    red = src.read(1).astype(np.float32)

with rasterio.open(nir_file) as src:
    nir = src.read(1).astype(np.float32)

# --------------------------------------------------
# Calculate NDVI
# --------------------------------------------------

ndvi = (nir - red) / (nir + red + 1e-10)

# --------------------------------------------------
# Create sample labels
#
# 0 = Water
# 1 = Bare Soil
# 2 = Vegetation
# --------------------------------------------------

labels = np.zeros(ndvi.shape, dtype=np.uint8)

labels[(ndvi >= 0.0) & (ndvi < 0.3)] = 1
labels[ndvi >= 0.3] = 2

# --------------------------------------------------
# Prepare training data
# --------------------------------------------------

X = ndvi.flatten().reshape(-1, 1)
y = labels.flatten()

valid = np.isfinite(X[:,0])
X = X[valid]
y = y[valid]

# --------------------------------------------------
# Train/Test Split
# --------------------------------------------------

X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    test_size=0.2,
    random_state=42
)

# --------------------------------------------------
# Neural Network
# --------------------------------------------------

model = MLPClassifier(
    hidden_layer_sizes=(10,),
    activation='relu',
    max_iter=500,
    random_state=42
)

model.fit(X_train, y_train)

# --------------------------------------------------
# Evaluation
# --------------------------------------------------

y_pred = model.predict(X_test)

print(classification_report(y_test, y_pred))

# --------------------------------------------------
# Save model
# --------------------------------------------------

with open("ndvi_classifier.pkl", "wb") as f:
    pickle.dump(model, f)

print("Model saved: ndvi_classifier.pkl")