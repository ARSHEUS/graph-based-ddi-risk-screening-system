# A Graph-Based Drug Interaction Risk Screening System

A final-year CSE research project implementing a graph-based, evidence-graded drug interaction screening system for patients on polypharmacy. 

## Architecture
- **Data Pipeline**: Python scripts to ingest DDInter 2.0, DrugBank, and RxNorm data into an embedded SQLite database.
- **Standardization**: `RxNormMapper` resolves input drug names (brand or generic) to standardized concepts using RxNorm terminology. Unresolved drugs fall back to strict matching but are preserved to maintain network integrity.
- **Graph Builder**: `NetworkX` is used to map a patient's regimen as a connected graph where nodes are medicines and edges are documented interactions weighted by DDInter severity.
- **Rule Engine**: Evaluates every interaction edge against DrugBank mechanism data (shared metabolic pathways and enzymes). Only interactions with high DDInter severity OR moderate severity confirmed by a biological mechanism overlap are flagged as high/moderate priority. Others are demoted to reduce alert fatigue.
- **API**: A `FastAPI` endpoint (`/screen`) serves the screening output.
- **Frontend**: A `React` (Vite) interface that allows clinicians to submit medicine lists and view a ranked, explainable risk report.

## Implementation Status (Stage 2 Complete)
- **Data Pipeline**: ✅ Implemented (RxNorm mapping, DDInter extraction, DrugBank mechanism extraction).
- **SQLite Database**: ✅ Configured and populated.
- **Graph Builder**: ✅ Implemented using NetworkX.
- **Rule Engine**: ✅ Implemented with explainable evidence output.
- **Decision Tree Classifier**: ⏳ *Pending*. Scikit-learn feature extraction and training stubs are prepared. Actual training requires validated ground-truth labeled regimens which are pending.
- **API Endpoint**: ✅ Implemented (`/screen`).
- **Frontend**: ✅ Implemented with dynamic medicine input and clear, color-coded risk display.

## How to Run the Demo

### 1. Backend & Database Setup
Open a terminal in the `backend` directory.

1. Create and activate a Python virtual environment:
   ```bash
   python -m venv venv
   # On Windows:
   .\venv\Scripts\activate
   # On macOS/Linux:
   source venv/bin/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. **Populate the Database** (Required before running the API):
   *(Note: The provided RxNorm dataset is a small sample, but the loader handles fallbacks appropriately to preserve interaction network integrity).*
   ```bash
   # Set PYTHONPATH to include the backend folder
   $env:PYTHONPATH="C:\Users\Arshadali\OneDrive\Desktop\Major_Project\backend"
   
   python app/data_pipeline/ddinter_loader.py
   python app/data_pipeline/drugbank_loader.py
   ```
4. Start the FastAPI server:
   ```bash
   python -m uvicorn app.main:app --port 8000
   ```
   The API will be available at `http://localhost:8000/docs`

### 2. Frontend Setup
Open a new terminal in the `frontend` directory.

1. Install dependencies:
   ```bash
   npm install
   ```
2. Start the Vite development server:
   ```bash
   npm run dev
   ```
3. Open the browser at `http://localhost:5173`.

### 3. Demo Test Data
To test the pipeline end-to-end with the currently loaded sample data, enter the following medicines in the UI:
- `Castor oil`
- `Abiraterone`

You will see the system map the inputs, identify a moderate interaction, and explain its mechanism support status.
