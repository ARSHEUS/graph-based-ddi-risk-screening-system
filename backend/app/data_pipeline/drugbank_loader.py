import os
import pandas as pd
from pathlib import Path
from app.data_pipeline.rxnorm_mapper import RxNormMapper
from app.core.database import SessionLocal, engine
from app.models.db_models import Base, DrugMechanism

def load_drugbank_data():
    base_dir = Path(__file__).resolve().parent.parent.parent
    drugbank_path = base_dir / "data" / "datasets" / "drugbank" / "drugbank_clean_formatted.csv"
    
    # Initialize DB
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    
    # Check if already loaded
    if db.query(DrugMechanism).count() > 0:
        print("DrugBank data already loaded.")
        db.close()
        return

    mapper = RxNormMapper()
    
    if not os.path.exists(drugbank_path):
        print(f"Warning: DrugBank file not found at {drugbank_path}")
        db.close()
        return
        
    print(f"Processing {drugbank_path}...")
    try:
        # Load CSV, mixed types warning handled by low_memory
        df = pd.read_csv(drugbank_path, low_memory=False)
        mechanisms_to_insert = []
        inserted_drugs = set()
        
        for _, row in df.iterrows():
            name = str(row['name'])
            if pd.isna(name) or not name or name == 'nan':
                continue
                
            map_res = mapper.standardize(name)
            gen_name = map_res['generic_name']
            if gen_name in inserted_drugs:
                continue
                
            inserted_drugs.add(gen_name)
            mechanisms_to_insert.append(DrugMechanism(
                generic_name=gen_name,
                pathways=str(row['pathways']) if pd.notna(row['pathways']) else None,
                enzymes=str(row['enzymes']) if pd.notna(row['enzymes']) else None,
                targets=str(row['targets']) if pd.notna(row['targets']) else None,
                mechanism_of_action=str(row['mechanism-of-action']) if pd.notna(row['mechanism-of-action']) else None
            ))
                
        db.add_all(mechanisms_to_insert)
        db.commit()
        print(f"Loaded {len(mechanisms_to_insert)} drug mechanisms from DrugBank.")
    except Exception as e:
        print(f"Error processing DrugBank: {e}")

    db.close()

if __name__ == "__main__":
    load_drugbank_data()
