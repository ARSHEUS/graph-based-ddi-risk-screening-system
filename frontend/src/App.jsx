import React, { useState, useEffect } from 'react';
import { 
  AlertTriangle, Info, CheckCircle, Search, X, ShieldAlert, 
  Activity, Database, Network, ChevronRight, FlaskConical, Pill
} from 'lucide-react';
import './App.css';

function App() {
  const [medicines, setMedicines] = useState(['', '']); // Start with 2 empty fields
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [showAbout, setShowAbout] = useState(false);

  const addMedicine = () => {
    setMedicines([...medicines, '']);
  };

  const removeMedicine = (index) => {
    const newMeds = [...medicines];
    newMeds.splice(index, 1);
    setMedicines(newMeds);
  };

  const handleMedicineChange = (index, value) => {
    const newMeds = [...medicines];
    newMeds[index] = value;
    setMedicines(newMeds);
  };

  const submitScreening = async () => {
    const validMeds = medicines.filter(m => m.trim() !== '');
    if (validMeds.length < 2) {
      setError('Please enter at least two medicines to screen for interactions.');
      return;
    }

    setLoading(true);
    setError('');
    setReport(null);

    try {
      // Create a minimum 2 second artificial delay for the "processing" effect
      const minDelay = new Promise(resolve => setTimeout(resolve, 2000));
      
      const apiCall = fetch('http://localhost:8000/screen', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ medicines: validMeds })
      });

      // Wait for both the API to finish AND the 2 seconds to pass
      const [response] = await Promise.all([apiCall, minDelay]);

      if (!response.ok) {
        throw new Error('Screening failed. Please check the backend server.');
      }

      const data = await response.json();
      setReport(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const getPriorityTheme = (priority) => {
    switch (priority) {
      case 'High': return { bg: 'bg-rose-50', border: 'border-rose-200', text: 'text-rose-800', icon: 'text-rose-600', badge: 'bg-rose-100 text-rose-800' };
      case 'Moderate': return { bg: 'bg-amber-50', border: 'border-amber-200', text: 'text-amber-800', icon: 'text-amber-600', badge: 'bg-amber-100 text-amber-800' };
      case 'Low': return { bg: 'bg-blue-50', border: 'border-blue-200', text: 'text-blue-800', icon: 'text-blue-600', badge: 'bg-blue-100 text-blue-800' };
      case 'Safe': return { bg: 'bg-emerald-50', border: 'border-emerald-200', text: 'text-emerald-800', icon: 'text-emerald-600', badge: 'bg-emerald-100 text-emerald-800' };
      default: return { bg: 'bg-gray-50', border: 'border-gray-200', text: 'text-gray-800', icon: 'text-gray-600', badge: 'bg-gray-100 text-gray-800' };
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 font-sans text-slate-900 selection:bg-indigo-100 selection:text-indigo-900">
      
      {/* Navigation Header */}
      <header className="bg-white border-b border-slate-200 shadow-sm sticky top-0 z-10">
        <div className="max-w-6xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center space-x-3">
            <div className="bg-indigo-600 p-2 rounded-lg text-white">
              <Network size={24} />
            </div>
            <h1 className="text-xl font-bold tracking-tight text-slate-800 hidden sm:block">
              Graph-Based Drug Interaction Risk Screening
            </h1>
            <h1 className="text-xl font-bold tracking-tight text-slate-800 sm:hidden">
              DDI Screener
            </h1>
          </div>
          <button 
            onClick={() => setShowAbout(!showAbout)}
            className="flex items-center space-x-2 px-4 py-2 text-sm font-medium text-indigo-600 bg-indigo-50 hover:bg-indigo-100 rounded-full transition-colors"
          >
            <Info size={16} />
            <span>About Project</span>
          </button>
        </div>
      </header>

      <main className="max-w-4xl mx-auto px-6 py-8 space-y-8">
        
        {/* About Section Toggle */}
        {showAbout && (
          <div className="bg-indigo-600 text-white p-8 rounded-2xl shadow-md animate-in slide-in-from-top-4 fade-in duration-300">
            <div className="flex justify-between items-start mb-4">
              <h2 className="text-2xl font-bold flex items-center"><ShieldAlert className="mr-3" /> About the System</h2>
              <button onClick={() => setShowAbout(false)} className="text-indigo-200 hover:text-white transition-colors">
                <X size={24} />
              </button>
            </div>
            <p className="text-indigo-100 mb-6 leading-relaxed text-lg">
              Patients on polypharmacy (taking multiple medications) face complex risks that traditional pair-by-pair checkers often miss or over-flag. This research prototype uses graph theory to map a patient's complete regimen.
            </p>
            <div className="grid sm:grid-cols-3 gap-6">
              <div className="bg-indigo-700/50 p-4 rounded-xl">
                <Database className="mb-3 text-indigo-300" size={24} />
                <h3 className="font-semibold mb-2">Standardized Data</h3>
                <p className="text-sm text-indigo-200 leading-relaxed">Inputs are mapped to generic concepts using RxNorm, then checked against the authoritative DDInter 2.0 database.</p>
              </div>
              <div className="bg-indigo-700/50 p-4 rounded-xl">
                <Network className="mb-3 text-indigo-300" size={24} />
                <h3 className="font-semibold mb-2">Graph Representation</h3>
                <p className="text-sm text-indigo-200 leading-relaxed">The entire regimen is built as a NetworkX graph, showing exactly how interactions cascade across multiple prescriptions.</p>
              </div>
              <div className="bg-indigo-700/50 p-4 rounded-xl">
                <FlaskConical className="mb-3 text-indigo-300" size={24} />
                <h3 className="font-semibold mb-2">Evidence-Graded Rules</h3>
                <p className="text-sm text-indigo-200 leading-relaxed">Alert fatigue is reduced by demoting interactions that lack documented biological mechanism support in DrugBank.</p>
              </div>
            </div>
          </div>
        )}

        {/* Input Section */}
        <section className="bg-white p-8 rounded-2xl shadow-sm border border-slate-200">
          <div className="mb-6">
            <h2 className="text-xl font-bold text-slate-800 mb-2 flex items-center">
              <Pill className="mr-2 text-indigo-500" /> Patient Regimen Input
            </h2>
            <p className="text-slate-500 text-sm">
              Enter the names of the medications (generic or brand) the patient is currently taking.
            </p>
          </div>

          <div className="space-y-4">
            {medicines.map((med, index) => (
              <div key={index} className="flex items-center space-x-3 group">
                <div className="w-8 h-8 rounded-full bg-slate-100 text-slate-400 flex items-center justify-center font-medium text-sm border border-slate-200">
                  {index + 1}
                </div>
                <input
                  type="text"
                  value={med}
                  onChange={(e) => handleMedicineChange(index, e.target.value)}
                  placeholder="e.g. Castor oil, Abiraterone, Betamethasone..."
                  className="flex-1 p-3 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 focus:bg-white outline-none transition-all placeholder:text-slate-400"
                />
                <button 
                  onClick={() => removeMedicine(index)} 
                  disabled={medicines.length <= 2}
                  className="p-3 text-slate-400 hover:text-rose-500 hover:bg-rose-50 rounded-xl transition-colors disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400"
                  aria-label="Remove medicine"
                >
                  <X size={20} />
                </button>
              </div>
            ))}
          </div>

          <div className="mt-4 flex justify-start">
            <button 
              onClick={addMedicine} 
              className="px-5 py-2.5 text-indigo-600 bg-white border-2 border-indigo-100 rounded-xl hover:bg-indigo-50 hover:border-indigo-200 font-semibold transition-colors flex items-center justify-center"
            >
              <span className="mr-2 text-xl">+</span> Add Medication
            </button>
          </div>

          <div className="mt-8 border-t border-slate-100 pt-6">
            <button 
              onClick={submitScreening}
              disabled={loading}
              className="w-full py-4 bg-indigo-600 text-white rounded-xl hover:bg-indigo-700 hover:shadow-lg hover:shadow-indigo-200 text-lg font-bold disabled:opacity-70 flex items-center justify-center transition-all"
            >
              {loading ? (
                <>
                  <Activity className="animate-spin mr-3" size={24} />
                  Analyzing Graph...
                </>
              ) : (
                <>
                  <Search size={24} className="mr-2" /> Screen for Interactions
                </>
              )}
            </button>
          </div>

          {error && (
            <div className="mt-6 p-4 bg-rose-50 text-rose-700 border border-rose-100 rounded-xl flex items-start animate-in fade-in">
              <AlertTriangle size={20} className="mr-3 flex-shrink-0 mt-0.5 text-rose-500" />
              <span className="font-medium">{error}</span>
            </div>
          )}
        </section>

        {/* Loading State Skeleton */}
        {loading && !report && (
          <div className="bg-white p-8 rounded-2xl shadow-sm border border-slate-200 animate-pulse">
            <div className="h-6 bg-slate-200 rounded w-1/3 mb-6"></div>
            <div className="space-y-4">
              <div className="h-24 bg-slate-100 rounded-xl w-full"></div>
              <div className="h-24 bg-slate-100 rounded-xl w-full"></div>
            </div>
          </div>
        )}

        {/* Output Section */}
        {report && !loading && (
          <section className="space-y-6 animate-in slide-in-from-bottom-8 fade-in duration-500">
            <div className="flex items-center space-x-2 px-2">
              <h2 className="text-2xl font-bold text-slate-800">Screening Report</h2>
              <div className="h-px bg-slate-200 flex-1 ml-4"></div>
            </div>

            {/* Overall Priority Card */}
            <div className={`p-8 rounded-2xl border-2 shadow-sm relative overflow-hidden ${getPriorityTheme(report.overall_priority).bg} ${getPriorityTheme(report.overall_priority).border}`}>
              <div className="absolute top-0 right-0 p-8 opacity-10">
                {report.overall_priority === 'Safe' ? <CheckCircle size={120} /> : <AlertTriangle size={120} />}
              </div>
              
              <div className="relative z-10">
                <div className="flex items-center mb-3">
                  <div className={`mr-3 ${getPriorityTheme(report.overall_priority).icon}`}>
                    {report.overall_priority === 'Safe' ? <CheckCircle size={32} /> : <AlertTriangle size={32} />}
                  </div>
                  <span className={`text-sm font-bold uppercase tracking-wider ${getPriorityTheme(report.overall_priority).text}`}>
                    Overall Priority
                  </span>
                </div>
                
                <h3 className={`text-4xl font-extrabold mb-4 ${getPriorityTheme(report.overall_priority).text}`}>
                  {report.overall_priority} Risk
                </h3>
                
                <p className={`text-lg font-medium leading-relaxed max-w-2xl ${getPriorityTheme(report.overall_priority).text} opacity-90`}>
                  {report.reasoning_summary}
                </p>
                
                <div className="mt-8 flex flex-wrap gap-4">
                  <div className="bg-white/60 px-4 py-2 rounded-lg border border-white/40 text-sm font-semibold flex items-center backdrop-blur-sm">
                    <Network size={16} className="mr-2 opacity-70" />
                    Nodes: {report.graph_summary.nodes}
                  </div>
                  <div className="bg-white/60 px-4 py-2 rounded-lg border border-white/40 text-sm font-semibold flex items-center backdrop-blur-sm">
                    <Activity size={16} className="mr-2 opacity-70" />
                    Edges: {report.graph_summary.edges}
                  </div>
                  <div className="bg-white/60 px-4 py-2 rounded-lg border border-white/40 text-sm font-semibold flex items-center backdrop-blur-sm">
                    <FlaskConical size={16} className="mr-2 opacity-70" />
                    Mechanisms Confirmed: {report.flagged_interaction_count}
                  </div>
                </div>
              </div>
            </div>

            {/* Interactions Detail */}
            <div className="bg-white p-8 rounded-2xl shadow-sm border border-slate-200">
              <h3 className="text-xl font-bold mb-6 text-slate-800 border-b border-slate-100 pb-4">
                Identified Interactions ({report.interactions.length})
              </h3>
              
              {report.interactions.length === 0 ? (
                <div className="text-center py-12 bg-slate-50 rounded-xl border border-dashed border-slate-300">
                  <CheckCircle size={48} className="mx-auto text-emerald-400 mb-4" />
                  <p className="text-lg font-medium text-slate-600">No documented interactions found</p>
                  <p className="text-slate-500 mt-1">This specific combination of standard medicines appears clear.</p>
                </div>
              ) : (
                <div className="space-y-6">
                  {report.interactions.map((interaction, idx) => {
                    const theme = getPriorityTheme(interaction.priority);
                    return (
                      <div key={idx} className={`p-6 rounded-xl border transition-all hover:shadow-md bg-white ${theme.border}`}>
                        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4">
                          <div className="flex items-center space-x-3 text-lg font-bold text-slate-800">
                            <span className="truncate max-w-[200px] sm:max-w-xs block" title={interaction.drug_a}>{interaction.drug_a}</span>
                            <ChevronRight className="text-slate-300 flex-shrink-0" />
                            <span className="truncate max-w-[200px] sm:max-w-xs block" title={interaction.drug_b}>{interaction.drug_b}</span>
                          </div>
                          <div className="flex items-center space-x-2">
                            <span className={`px-3 py-1 text-xs font-bold uppercase tracking-wide rounded-full ${theme.badge}`}>
                              {interaction.severity} Severity
                            </span>
                            <span className={`px-3 py-1 text-xs font-bold uppercase tracking-wide rounded-full ${interaction.mechanism_support_status === 'Confirmed' ? 'bg-indigo-100 text-indigo-800' : 'bg-slate-100 text-slate-600'}`}>
                              {interaction.priority} Priority
                            </span>
                          </div>
                        </div>
                        
                        <div className="bg-slate-50 p-4 rounded-lg border border-slate-100 flex items-start">
                          <Info size={20} className={`${theme.icon} mr-3 flex-shrink-0 mt-0.5`} />
                          <div>
                            <p className="font-semibold text-slate-700 mb-1">
                              Mechanism Support: <span className={interaction.mechanism_support_status === 'Confirmed' ? 'text-indigo-600' : 'text-slate-500'}>{interaction.mechanism_support_status}</span>
                            </p>
                            <p className="text-slate-600 text-sm leading-relaxed">{interaction.explanation}</p>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
            
            {/* Input Processing Log */}
            <div className="bg-white p-8 rounded-2xl shadow-sm border border-slate-200">
              <h3 className="text-lg font-bold mb-6 text-slate-800 flex items-center">
                <Database className="mr-2 text-slate-400" size={20} /> Input Processing Log
              </h3>
              <div className="grid md:grid-cols-2 gap-8">
                <div className="bg-slate-50 p-5 rounded-xl border border-slate-100">
                  <h4 className="font-semibold text-slate-700 mb-4 flex items-center">
                    <span className="w-2 h-2 rounded-full bg-emerald-400 mr-2"></span> Standardized (RxNorm)
                  </h4>
                  {Object.keys(report.standardized_inputs).length === 0 ? (
                    <p className="text-slate-400 text-sm italic">No inputs matched exactly with available RxNorm data.</p>
                  ) : (
                    <ul className="space-y-3">
                      {Object.entries(report.standardized_inputs).map(([orig, std]) => (
                        <li key={orig} className="text-sm bg-white p-3 rounded shadow-sm border border-slate-200 break-words">
                          <span className="font-medium text-slate-800 block mb-1">Input: "{orig}"</span>
                          <span className="text-emerald-600 font-medium">Mapped: {std}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="bg-slate-50 p-5 rounded-xl border border-slate-100">
                  <h4 className="font-semibold text-slate-700 mb-4 flex items-center">
                    <span className="w-2 h-2 rounded-full bg-amber-400 mr-2"></span> Unresolved (Original Name Kept)
                  </h4>
                  {report.unknown_inputs.length === 0 ? (
                    <p className="text-slate-400 text-sm italic">All inputs successfully mapped.</p>
                  ) : (
                    <ul className="space-y-2">
                      {report.unknown_inputs.map(unk => (
                        <li key={unk} className="text-sm bg-white p-3 rounded shadow-sm border border-slate-200 font-medium text-slate-700">
                          {unk}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>
          </section>
        )}
      </main>
    </div>
  );
}

export default App;
