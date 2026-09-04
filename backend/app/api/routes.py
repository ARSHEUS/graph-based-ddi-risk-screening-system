from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List
from app.graph.builder import GraphBuilder
from app.engine.rule_engine import RuleEngine
from app.engine.naive_counter import NaiveCounter

router = APIRouter()

class ScreenRequest(BaseModel):
    medicines: List[str]

@router.post("/screen")
def screen_medicines(req: ScreenRequest):
    if not req.medicines or len(req.medicines) < 2:
        raise HTTPException(status_code=400, detail="Please provide at least two medicines to screen.")
        
    builder = GraphBuilder()
    engine = RuleEngine()
    naive = NaiveCounter()
    
    G, standardized, unknown = builder.build_regimen_graph(req.medicines)
    
    report = engine.evaluate_graph(G)
    naive_report = naive.count(G)
    
    # Add input tracking to report
    report['standardized_inputs'] = standardized
    report['unknown_inputs'] = unknown
    report['naive_baseline'] = naive_report
    
    return report
