"use client";

import React, { useState, useEffect, useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, PatientCreate } from "@/lib/api";
import {
  Search, User, Play, Loader2, Plus, X, Mic, Stethoscope,
  Calendar, Phone, Droplets, AlertTriangle, ChevronRight,
  LogOut, RefreshCw
} from "lucide-react";

/* ─────────────────────────────────────────────────────────────────────────────
   ADD PATIENT MODAL
──────────────────────────────────────────────────────────────────────────────*/
const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];

function AddPatientModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [form, setForm] = useState<PatientCreate>({
    full_name: "", date_of_birth: "", gender: "Male", phone: "",
    address: null, emergency_contact_name: null, emergency_contact_phone: null,
    blood_group: null, allergies: [],
  });
  const [allergyInput, setAllergyInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = (field: keyof PatientCreate, val: any) => setForm((f) => ({ ...f, [field]: val }));

  const addAllergy = () => {
    const a = allergyInput.trim();
    if (a && !form.allergies.includes(a)) {
      set("allergies", [...form.allergies, a]);
      setAllergyInput("");
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await api.createPatient(form);
      onCreated();
      onClose();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="w-full max-w-md bg-slate-900 border border-slate-700 rounded-3xl shadow-2xl
                      max-h-[90vh] overflow-y-auto">
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-slate-800 sticky top-0 bg-slate-900 z-10">
          <div className="flex items-center gap-2">
            <User className="h-5 w-5 text-blue-400" />
            <h2 className="font-bold text-white">New Patient</h2>
          </div>
          <button onClick={onClose}
            className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 transition-colors">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {error && (
            <div className="bg-red-950/50 border border-red-800 text-red-400 text-xs px-3 py-2.5 rounded-xl">
              {error}
            </div>
          )}

          {/* Full name */}
          <div>
            <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">Full Name *</label>
            <input required value={form.full_name} onChange={(e) => set("full_name", e.target.value)}
              placeholder="Patient full name"
              className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                         placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors" />
          </div>

          <div className="grid grid-cols-2 gap-3">
            {/* DOB */}
            <div>
              <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">Date of Birth *</label>
              <input required type="date" value={form.date_of_birth} onChange={(e) => set("date_of_birth", e.target.value)}
                className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                           focus:outline-none focus:border-blue-500 transition-colors" />
            </div>

            {/* Gender */}
            <div>
              <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">Gender *</label>
              <select value={form.gender} onChange={(e) => set("gender", e.target.value)}
                className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                           focus:outline-none focus:border-blue-500 transition-colors appearance-none">
                <option>Male</option>
                <option>Female</option>
                <option>Other</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            {/* Phone */}
            <div>
              <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">Phone *</label>
              <input required type="tel" value={form.phone} onChange={(e) => set("phone", e.target.value)}
                placeholder="+91 98765 43210"
                className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                           placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors" />
            </div>

            {/* Blood Group */}
            <div>
              <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">Blood Group</label>
              <select value={form.blood_group || ""} onChange={(e) => set("blood_group", e.target.value || null)}
                className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                           focus:outline-none focus:border-blue-500 transition-colors appearance-none">
                <option value="">Unknown</option>
                {BLOOD_GROUPS.map((b) => <option key={b}>{b}</option>)}
              </select>
            </div>
          </div>

          {/* Allergies */}
          <div>
            <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">
              Known Allergies
            </label>
            <div className="flex gap-2">
              <input
                value={allergyInput}
                onChange={(e) => setAllergyInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addAllergy(); } }}
                placeholder="e.g. Penicillin"
                className="flex-1 bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                           placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors" />
              <button type="button" onClick={addAllergy}
                className="px-3 py-2.5 bg-slate-700 hover:bg-slate-600 rounded-xl text-xs font-bold text-white transition-colors">
                Add
              </button>
            </div>
            {form.allergies.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mt-2">
                {form.allergies.map((a) => (
                  <span key={a} className="flex items-center gap-1 px-2.5 py-1 bg-amber-900/50 border border-amber-700/50
                                           text-amber-300 text-xs rounded-lg font-medium">
                    {a}
                    <button type="button" onClick={() => set("allergies", form.allergies.filter((x) => x !== a))}
                      className="hover:text-red-400 transition-colors">×</button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <button type="submit" disabled={loading}
            className="w-full py-3.5 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-sm font-bold
                       transition-all active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed">
            {loading ? (
              <span className="flex items-center justify-center gap-2">
                <Loader2 className="h-4 w-4 animate-spin" /> Creating...
              </span>
            ) : "Create Patient"}
          </button>
        </form>
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────────────────────
   DOCTOR QUEUE DASHBOARD
──────────────────────────────────────────────────────────────────────────────*/
export default function DoctorDashboard() {
  const router = useRouter();
  const queryClient = useQueryClient();

  const [searchQuery, setSearchQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [showAddModal, setShowAddModal] = useState(false);
  const [doctor, setDoctor] = useState<{ full_name: string; specialization: string } | null>(null);

  useEffect(() => {
    api.getMe().then(setDoctor).catch(() => {});
  }, []);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(searchQuery), 300);
    return () => clearTimeout(t);
  }, [searchQuery]);

  const { data: patients = [], isLoading, refetch } = useQuery({
    queryKey: ["patients", debouncedQuery],
    queryFn: () => api.searchPatients(debouncedQuery, "name"),
  });

  const handleLogout = () => {
    api.logout();
    router.push("/login");
  };

  const startConsultation = (patientId: string) => {
    router.push(`/patient/${patientId}/consultation`);
  };

  const patientAge = (dob: string) => {
    if (!dob) return "";
    const age = Math.floor((Date.now() - new Date(dob).getTime()) / (1000 * 60 * 60 * 24 * 365.25));
    return `${age}y`;
  };

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col" style={{ fontFamily: "'Inter', sans-serif" }}>

      {/* Add Patient Modal */}
      {showAddModal && (
        <AddPatientModal
          onClose={() => setShowAddModal(false)}
          onCreated={() => queryClient.invalidateQueries({ queryKey: ["patients"] })}
        />
      )}

      {/* ── Header ──────────────────────────────────────────────────────────── */}
      <header className="bg-slate-900 border-b border-slate-800 px-4 py-3.5 flex items-center justify-between sticky top-0 z-30">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-blue-600/20 border border-blue-500/20 flex items-center justify-center">
            <Stethoscope className="h-4.5 w-4.5 text-blue-400" />
          </div>
          <div>
            <h1 className="font-bold text-white text-sm leading-tight">
              {doctor?.full_name ? `Dr. ${doctor.full_name.split(" ").pop()}` : "Doctor"}
            </h1>
            <p className="text-[10px] text-slate-500">{doctor?.specialization || "MetroVoice AI"}</p>
          </div>
        </div>
        <button onClick={handleLogout}
          className="flex items-center gap-1.5 text-slate-500 hover:text-white text-xs font-bold
                     px-3 py-2 rounded-xl hover:bg-slate-800 transition-colors">
          <LogOut className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">Sign out</span>
        </button>
      </header>

      {/* ── Main content ─────────────────────────────────────────────────────── */}
      <main className="flex-1 overflow-y-auto px-4 py-5 pb-24 max-w-2xl mx-auto w-full">

        {/* Welcome banner */}
        <div className="bg-gradient-to-r from-blue-600/20 to-violet-600/10 border border-blue-800/30
                        rounded-2xl p-4 mb-5 flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-blue-600/30 flex items-center justify-center shrink-0">
            <Mic className="h-5 w-5 text-blue-400" />
          </div>
          <div>
            <p className="font-bold text-white text-sm">Ready to prescribe with your voice</p>
            <p className="text-xs text-slate-400 mt-0.5">Select a patient below to start consultation</p>
          </div>
        </div>

        {/* Search + Add row */}
        <div className="flex gap-2 mb-4">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500 pointer-events-none" />
            <input
              id="patient-search"
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search patient by name..."
              className="w-full pl-9 pr-3.5 py-3 bg-slate-800 border border-slate-700 rounded-xl text-sm text-white
                         placeholder-slate-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500
                         transition-colors"
            />
          </div>
          <button
            id="add-patient-btn"
            onClick={() => setShowAddModal(true)}
            className="flex items-center gap-1.5 bg-blue-600 hover:bg-blue-500 px-4 py-3 rounded-xl
                       text-sm font-bold text-white transition-all active:scale-95 shrink-0">
            <Plus className="h-4 w-4" />
            <span className="hidden sm:inline">New Patient</span>
          </button>
          <button onClick={() => refetch()}
            className="p-3 bg-slate-800 hover:bg-slate-700 rounded-xl text-slate-400 hover:text-white transition-colors">
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>

        {/* Stats bar */}
        <div className="grid grid-cols-2 gap-3 mb-5">
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3">
            <p className="text-2xl font-bold text-white">{patients.length}</p>
            <p className="text-xs text-slate-500 mt-0.5">Patients in queue</p>
          </div>
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3">
            <p className="text-2xl font-bold text-emerald-400">Ready</p>
            <p className="text-xs text-slate-500 mt-0.5">Voice system</p>
          </div>
        </div>

        {/* Patient list */}
        {isLoading ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 className="h-6 w-6 text-blue-400 animate-spin" />
          </div>
        ) : patients.length === 0 ? (
          <div className="text-center py-16">
            <User className="h-12 w-12 text-slate-700 mx-auto mb-3" />
            <p className="text-slate-400 font-medium text-sm">
              {debouncedQuery ? `No patients matching "${debouncedQuery}"` : "No patients yet"}
            </p>
            <p className="text-slate-600 text-xs mt-1">
              {debouncedQuery ? "Try a different search" : "Add your first patient to get started"}
            </p>
            {!debouncedQuery && (
              <button onClick={() => setShowAddModal(true)}
                className="mt-4 flex items-center gap-2 mx-auto bg-blue-600 hover:bg-blue-500
                           px-4 py-2.5 rounded-xl text-sm font-bold text-white transition-colors">
                <Plus className="h-4 w-4" /> Add First Patient
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-2.5">
            {patients.map((patient) => (
              <div key={patient.id}
                className="bg-slate-900 border border-slate-800 rounded-2xl p-4
                           hover:border-slate-700 hover:bg-slate-800/60 transition-all group">
                <div className="flex items-start gap-3">
                  {/* Avatar */}
                  <div className="w-10 h-10 rounded-full bg-blue-600/20 border border-blue-500/20
                                  flex items-center justify-center shrink-0">
                    <User className="h-5 w-5 text-blue-400" />
                  </div>

                  {/* Info */}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <p className="font-bold text-white text-sm truncate">{patient.full_name}</p>
                      {patient.allergies.length > 0 && (
                        <div className="flex items-center gap-1 bg-amber-900/40 border border-amber-700/40
                                        px-2 py-0.5 rounded-lg shrink-0">
                          <AlertTriangle className="h-3 w-3 text-amber-400" />
                          <span className="text-[10px] text-amber-400 font-bold">{patient.allergies.length}</span>
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1.5">
                      {patient.date_of_birth && (
                        <span className="flex items-center gap-1 text-xs text-slate-500">
                          <Calendar className="h-3 w-3" />
                          {patientAge(patient.date_of_birth)}
                          {patient.gender ? ` · ${patient.gender[0]}` : ""}
                        </span>
                      )}
                      {patient.blood_group && (
                        <span className="flex items-center gap-1 text-xs text-red-400 font-bold">
                          <Droplets className="h-3 w-3" />
                          {patient.blood_group}
                        </span>
                      )}
                      {patient.phone && (
                        <span className="flex items-center gap-1 text-xs text-slate-500">
                          <Phone className="h-3 w-3" />
                          {patient.phone}
                        </span>
                      )}
                    </div>

                    {patient.allergies.length > 0 && (
                      <div className="flex flex-wrap gap-1 mt-2">
                        {patient.allergies.slice(0, 3).map((a) => (
                          <span key={a} className="px-1.5 py-0.5 bg-amber-900/40 text-amber-400 text-[10px] rounded-md font-medium">
                            {a}
                          </span>
                        ))}
                        {patient.allergies.length > 3 && (
                          <span className="text-[10px] text-slate-500">+{patient.allergies.length - 3} more</span>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Start consultation CTA */}
                  <button
                    id={`consult-btn-${patient.id}`}
                    onClick={() => startConsultation(patient.id)}
                    className="flex items-center gap-1.5 bg-blue-600 hover:bg-blue-500
                               px-3 py-2.5 rounded-xl text-xs font-bold text-white
                               transition-all active:scale-95 shrink-0 shadow-lg shadow-blue-600/20">
                    <Mic className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Consult</span>
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
