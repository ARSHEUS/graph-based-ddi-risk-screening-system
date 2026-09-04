import os
import csv
from pathlib import Path

class RxNormMapper:
    def __init__(self, rxnconso_path: str = None):
        if rxnconso_path is None:
            # Default to the supplied dataset
            base_dir = Path(__file__).resolve().parent.parent.parent
            rxnconso_path = base_dir / "data" / "datasets" / "rxnorm" / "RXNCONSO.csv"
        
        self.rxnconso_path = rxnconso_path
        self.str_to_rxcui = {}
        self.rxcui_to_name = {}
        self._load_data()

    def _load_data(self):
        if not os.path.exists(self.rxnconso_path):
            print(f"Warning: RxNorm file not found at {self.rxnconso_path}")
            return

        with open(self.rxnconso_path, 'r', encoding='utf-8') as f:
            reader = csv.reader(f, delimiter=',')
            for row in reader:
                if len(row) < 15:
                    continue
                rxcui = row[0]
                term_type = row[12]
                name_str = row[14]
                
                # We normalize the string to lowercase for easier matching
                norm_str = name_str.lower()
                self.str_to_rxcui[norm_str] = rxcui
                
                # Try to prefer standard names if possible (TTY = IN, PIN)
                if rxcui not in self.rxcui_to_name or term_type in ('IN', 'PIN', 'MIN'):
                    self.rxcui_to_name[rxcui] = name_str

    def standardize(self, drug_name: str) -> dict:
        """
        Attempts to standardize a drug name.
        Returns a dict: {'status': 'success'|'unresolved', 'rxcui': str|None, 'generic_name': str|None, 'original': str}
        """
        if not drug_name:
            return {'status': 'unresolved', 'rxcui': None, 'generic_name': None, 'original': drug_name}
            
        norm_input = drug_name.lower().strip()
        
        # 1. Exact case-insensitive match
        if norm_input in self.str_to_rxcui:
            rxcui = self.str_to_rxcui[norm_input]
            return {
                'status': 'success',
                'rxcui': rxcui,
                'generic_name': self.rxcui_to_name.get(rxcui, drug_name),
                'original': drug_name
            }
            
        # 2. Substring/normalized fallback match
        for known_str, rxcui in self.str_to_rxcui.items():
            if norm_input in known_str or known_str in norm_input:
                return {
                    'status': 'success',
                    'rxcui': rxcui,
                    'generic_name': self.rxcui_to_name.get(rxcui, known_str.title()),
                    'original': drug_name
                }
                
        # 3. Token fallback (e.g. "castor oil" -> match if "castor" and "oil" are both in known_str)
        tokens = [t for t in norm_input.replace('(', '').replace(')', '').split() if len(t) > 2]
        if tokens:
            for known_str, rxcui in self.str_to_rxcui.items():
                if all(t in known_str for t in tokens):
                    return {
                        'status': 'success',
                        'rxcui': rxcui,
                        'generic_name': self.rxcui_to_name.get(rxcui, known_str.title()),
                        'original': drug_name
                    }
                
        # Could not map confidently
        return {
            'status': 'unresolved',
            'rxcui': None,
            'generic_name': drug_name.title(),
            'original': drug_name
        }
