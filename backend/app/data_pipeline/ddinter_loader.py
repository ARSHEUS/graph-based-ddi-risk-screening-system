import os
import pandas as pd
from pathlib import Path
from app.data_pipeline.rxnorm_mapper import RxNormMapper
from app.core.database import SessionLocal, engine
from app.models.db_models import Base, Drug, Interaction

def load_ddinter_data():
    base_dir = Path(__file__).resolve().parent.parent.parent
    ddinter_dir = base_dir / "data" / "datasets" / "ddinter2.0"
    
    # Initialize DB
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    
    # Check if already loaded
    if db.query(Interaction).count() > 0:
        print("DDInter data already loaded.")
        db.close()
        return

    mapper = RxNormMapper()
    
    # Track unique interactions to handle duplicates/conflicting severity
    # Map from tuple(generic_a, generic_b) -> severity
    unique_interactions = {}
    
    # Known DDInter fields: 'DDInterID_A', 'Drug_A', 'DDInterID_B', 'Drug_B', 'Level'
    for file_name in os.listdir(ddinter_dir):
        if not file_name.endswith('.csv'):
            continue
            
        file_path = ddinter_dir / file_name
        print(f"Processing {file_path}...")
        
        try:
            df = pd.read_csv(file_path)
            for _, row in df.iterrows():
                drug_a = str(row['Drug_A'])
                drug_b = str(row['Drug_B'])
                level = str(row['Level'])
                
                # Standardize
                map_a = mapper.standardize(drug_a)
                map_b = mapper.standardize(drug_b)
                
                gen_a = map_a['generic_name']
                gen_b = map_b['generic_name']
                
                # Ensure consistent ordering for uniqueness
                pair = tuple(sorted([gen_a, gen_b]))
                
                # If conflict, we'll keep the most severe one (Major > Moderate > Minor)
                if pair in unique_interactions:
                    existing_level = unique_interactions[pair]
                    if existing_level != level:
                        if level == 'Major' or (level == 'Moderate' and existing_level == 'Minor'):
                            unique_interactions[pair] = level
                else:
                    unique_interactions[pair] = level
        except Exception as e:
            print(f"Error processing {file_name}: {e}")

    # Insert into DB
    interactions_to_insert = []
    drugs_to_insert = set()
    
    for (gen_a, gen_b), level in unique_interactions.items():
        drugs_to_insert.add(gen_a)
        drugs_to_insert.add(gen_b)
        interactions_to_insert.append(Interaction(
            drug_a=gen_a,
            drug_b=gen_b,
            severity=level
        ))
    
    # Insert Drugs
    for drug_name in drugs_to_insert:
        map_res = mapper.standardize(drug_name)
        db.add(Drug(
            generic_name=drug_name,
            rxnorm_id=map_res['rxcui']
        ))
        
    db.add_all(interactions_to_insert)
    db.commit()
    print(f"Loaded {len(drugs_to_insert)} drugs and {len(interactions_to_insert)} interactions.")
    db.close()

if __name__ == "__main__":
    load_ddinter_data()
