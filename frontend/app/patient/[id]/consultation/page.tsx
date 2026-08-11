"use client";

import React, { useState, useEffect, useRef, useCallback, use } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, Visit, Medicine } from "@/lib/api";
import LiveCaption from "@/components/LiveCaption";
import {
  ArrowLeft, Mic, MicOff, Square, Loader2, CheckCircle,
  Printer, AlertTriangle, ShieldCheck, Pill, Plus, Trash2,
  RefreshCw, Share2, ChevronDown, ChevronUp, User, Phone,
  Heart, Droplets, Sparkles, FileText, Send
} from "lucide-react";

/* ─────────────────────────────────────────────────────────────────────────────
   TYPES
──────────────────────────────────────────────────────────────────────────────*/
interface AllergyStatus {
  drug_name: string;
  has_conflict: boolean;
  conflict_details: string;
  allergy_data_present: boolean;
}

type RecordingState = "idle" | "recording" | "processing" | "done";

/* ─────────────────────────────────────────────────────────────────────────────
   HELPERS
──────────────────────────────────────────────────────────────────────────────*/
const parseFrequency = (f: string) => {
  const p = (f || "").split("-");
  if (p.length === 3) return { morn: p[0] === "1", aft: p[1] === "1", night: p[2] === "1" };
  return { morn: false, aft: false, night: false };
};
const fmtFreq = (m: boolean, a: boolean, n: boolean) =>
  `${m ? "1" : "0"}-${a ? "1" : "0"}-${n ? "1" : "0"}`;

/* ─────────────────────────────────────────────────────────────────────────────
   MAIN PAGE COMPONENT
──────────────────────────────────────────────────────────────────────────────*/
export default function ConsultationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id: patientId } = use(params);
  const router = useRouter();
  const queryClient = useQueryClient();

  /* ── State ──────────────────────────────────────────────────────────────── */
  const [visit, setVisit] = useState<Visit | null>(null);
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [recordingState, setRecordingState] = useState<RecordingState>("idle");
  const [transcript, setTranscript] = useState("");
  const [liveTranscript, setLiveTranscript] = useState({ finalText: "", interimText: "" });
  const [allergyStatuses, setAllergyStatuses] = useState<Record<string, AllergyStatus>>({});
  const [hasConflict, setHasConflict] = useState(false);
  const [chiefComplaint, setChiefComplaint] = useState("");
  const [isGeneratingPDF, setIsGeneratingPDF] = useState(false);
  const [pdfBlob, setPdfBlob] = useState<Blob | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" | "info" } | null>(null);
  const [showRxPanel, setShowRxPanel] = useState(false); // mobile bottom sheet toggle
  const [isParsing, setIsParsing] = useState(false);

  /* ── Refs ───────────────────────────────────────────────────────────────── */
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);

  /* ── Patient data ───────────────────────────────────────────────────────── */
  const { data: patient, isLoading: patientLoading } = useQuery({
    queryKey: ["patient", patientId],
    queryFn: () => api.getPatient(patientId),
  });

  /* ── Auto-start visit on mount ──────────────────────────────────────────── */
  useEffect(() => {
    if (!patientId) return;
    api.startVisit(patientId, "").then((v) => {
      setVisit(v);
      if (v.prescription?.medicines?.length) {
        setMedicines(v.prescription.medicines);
      }
    }).catch((e) => setError(e.message));
  }, [patientId]);

  /* ── Toast helper ───────────────────────────────────────────────────────── */
  const showToast = useCallback((msg: string, type: "success" | "error" | "info" = "info") => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 3500);
  }, []);

  /* ── Allergy check for a single drug ───────────────────────────────────── */
  const checkAllergy = useCallback(async (drugName: string, visitId: string) => {
    if (!drugName.trim() || allergyStatuses[drugName]) return;
    try {
      const token = localStorage.getItem("access_token");
      const res = await fetch(`/api/v1/visits/${visitId}/check-allergy`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ drug_name: drugName }),
      });
      if (!res.ok) return;
      const data = await res.json();
      setAllergyStatuses((prev) => ({ ...prev, [drugName]: data }));
      if (data.has_conflict) {
        setHasConflict(true);
        showToast(`🚨 Allergy conflict: ${drugName}`, "error");
      }
    } catch { /* silent */ }
  }, [allergyStatuses, showToast]);

  /* Run allergy check whenever medicines list changes ───────────────────── */
  useEffect(() => {
    if (!visit?.id) return;
    const newConflict = medicines.some((m) => allergyStatuses[m.name]?.has_conflict);
    setHasConflict(newConflict);
    medicines.forEach((m) => {
      if (m.name && !allergyStatuses[m.name]) {
        checkAllergy(m.name, visit.id);
      }
    });
  }, [medicines, visit?.id, checkAllergy, allergyStatuses]);

  /* ── Audio recording ────────────────────────────────────────────────────── */
  const startRecording = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      streamRef.current = stream;
      const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/mp4";
      const mr = new MediaRecorder(stream, { mimeType });
      mediaRecorderRef.current = mr;
      audioChunksRef.current = [];

      mr.ondataavailable = (e) => { if (e.data.size > 0) audioChunksRef.current.push(e.data); };
      mr.onstop = async () => {
        const blob = new Blob(audioChunksRef.current, { type: mimeType });
        await processAudio(blob);
        streamRef.current?.getTracks().forEach((t) => t.stop());
      };

      mr.start(250);
      setRecordingState("recording");
      setTranscript("");
      setLiveTranscript({ finalText: "", interimText: "🎙️ Listening..." });
      setPdfBlob(null);
    } catch (e: any) {
      setError("Microphone access denied. Please allow microphone in browser settings.");
    }
  }, []);

  const stopRecording = useCallback(() => {
    if (mediaRecorderRef.current?.state === "recording") {
      mediaRecorderRef.current.stop();
      setRecordingState("processing");
      setLiveTranscript({ finalText: "", interimText: "Processing speech..." });
    }
  }, []);

  const processAudio = useCallback(async (blob: Blob) => {
    try {
      const reader = new FileReader();
      reader.readAsDataURL(blob);
      reader.onloadend = async () => {
        const base64 = (reader.result as string).split(",")[1];
        const result = await api.transcribeAudio(base64, blob.type.includes("mp4") ? "m4a" : "webm");
        const text = result.transcript || "";
        setTranscript(text);
        setLiveTranscript({ finalText: text || "No speech detected. Try again.", interimText: "" });
        setRecordingState("done");

        if (text.trim()) {
          await parseTranscript(text);
        }
      };
    } catch (e: any) {
      setError("Transcription failed: " + e.message);
      setRecordingState("idle");
    }
  }, [visit]);

  /* ── Parse transcript → medicines ───────────────────────────────────────── */
  const parseTranscript = useCallback(async (text: string) => {
    if (!visit?.id || !text.trim()) return;
    setIsParsing(true);
    try {
      const result = await api.createPrescription(visit.id, { transcript: text });
      if (result.medicines?.length) {
        setMedicines(result.medicines);
        setShowRxPanel(true); // auto-open Rx panel on mobile
        showToast(`✅ ${result.medicines.length} medicine(s) parsed`, "success");
      } else {
        showToast("No medicines detected. Edit manually.", "info");
      }
    } catch (e: any) {
      showToast("Parse failed: " + e.message, "error");
    } finally {
      setIsParsing(false);
    }
  }, [visit?.id, showToast]);

  /* ── Medicine table CRUD ─────────────────────────────────────────────────── */
  const addMedicine = () => {
    setMedicines((prev) => [
      ...prev,
      { name: "", strength: "", frequency: "1-0-1", duration: "5 days", instructions: "", warnings: "" },
    ]);
    setShowRxPanel(true);
  };

  const updateMedicine = (idx: number, field: keyof Medicine, value: string) => {
    setMedicines((prev) => prev.map((m, i) => (i === idx ? { ...m, [field]: value } : m)));
    if (field === "name" && visit?.id) {
      // Debounce allergy check on name change
      const timer = setTimeout(() => checkAllergy(value, visit.id), 600);
      return () => clearTimeout(timer);
    }
  };

  const removeMedicine = (idx: number) => {
    setMedicines((prev) => prev.filter((_, i) => i !== idx));
  };

  /* ── Generate PDF ───────────────────────────────────────────────────────── */
  const generatePDF = useCallback(async () => {
    if (!visit?.id || !medicines.length) return;
    setIsGeneratingPDF(true);
    try {
      // Save medicines first
      if (visit.prescription?.id) {
        await api.updatePrescription(visit.prescription.id, medicines);
      } else {
        await api.createPrescription(visit.id, { medicines });
      }
      const refreshed = await api.getVisit(visit.id);
      setVisit(refreshed);
      const prescId = refreshed.prescription?.id;
      if (!prescId) throw new Error("No prescription ID returned");

      const blob = await api.getPrescriptionPDFBlob(prescId);
      setPdfBlob(blob);
      showToast("✅ Prescription ready!", "success");
    } catch (e: any) {
      showToast("PDF generation failed: " + e.message, "error");
    } finally {
      setIsGeneratingPDF(false);
    }
  }, [visit, medicines, showToast]);

  /* ── Download / Share ────────────────────────────────────────────────────── */
  const downloadPDF = () => {
    if (!pdfBlob) return;
    const url = URL.createObjectURL(pdfBlob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `prescription_${patient?.full_name?.replace(/\s+/g, "_") || "rx"}.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const sharePDF = async () => {
    if (!pdfBlob) return;
    const file = new File([pdfBlob], `prescription_${patient?.full_name}.pdf`, { type: "application/pdf" });
    if (navigator.share && navigator.canShare?.({ files: [file] })) {
      try {
        await navigator.share({ files: [file], title: "Prescription", text: `Prescription for ${patient?.full_name}` });
      } catch { /* user cancelled */ }
    } else {
      downloadPDF(); // fallback
    }
  };

  /* ── Save & complete visit ──────────────────────────────────────────────── */
  const saveAndComplete = useCallback(async () => {
    if (!visit?.id) return;
    setIsSaving(true);
    try {
      await api.updateVisit(visit.id, { chief_complaint: chiefComplaint, status: "completed" });
      showToast("✅ Visit saved", "success");
      setTimeout(() => router.push("/doctor"), 1200);
    } catch (e: any) {
      showToast("Save failed: " + e.message, "error");
    } finally {
      setIsSaving(false);
    }
  }, [visit?.id, chiefComplaint, showToast, router]);

  /* ─────────────────────────────────────────────────────────────────────────
     RENDER
  ────────────────────────────────────────────────────────────────────────── */
  if (patientLoading) {
    return (
      <div className="min-h-screen bg-slate-950 flex items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="h-8 w-8 text-blue-400 animate-spin" />
          <p className="text-slate-400 text-sm">Loading patient...</p>
        </div>
      </div>
    );
  }

  const allergyList = patient?.allergies || [];

  return (
    <div className="min-h-screen bg-slate-950 text-white flex flex-col" style={{ fontFamily: "'Inter', sans-serif" }}>

      {/* ── Toast ──────────────────────────────────────────────────────────── */}
      {toast && (
        <div className={`fixed top-4 left-1/2 -translate-x-1/2 z-50 px-4 py-3 rounded-xl text-sm font-semibold shadow-2xl transition-all
          ${toast.type === "error" ? "bg-red-600 text-white" : toast.type === "success" ? "bg-emerald-600 text-white" : "bg-blue-600 text-white"}`}>
          {toast.msg}
        </div>
      )}

      {/* ── Allergy Alert Banner ────────────────────────────────────────────── */}
      {hasConflict && (
        <div className="bg-red-600 text-white px-4 py-3 flex items-center gap-2 text-sm font-bold animate-pulse">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>ALLERGY CONFLICT DETECTED — Review prescription before printing</span>
        </div>
      )}

      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <header className="bg-slate-900 border-b border-slate-800 px-4 py-3 flex items-center gap-3 sticky top-0 z-40">
        <button onClick={() => router.push("/doctor")}
          className="p-2 rounded-xl hover:bg-slate-800 transition-colors text-slate-400 hover:text-white">
          <ArrowLeft className="h-5 w-5" />
        </button>
        <div className="flex-1 min-w-0">
          <h1 className="font-bold text-white text-base truncate">{patient?.full_name || "Patient"}</h1>
          <p className="text-xs text-slate-400">
            {patient?.blood_group && <span className="text-red-400 font-bold mr-2">🩸 {patient.blood_group}</span>}
            {allergyList.length > 0 && (
              <span className="text-amber-400 font-semibold">
                ⚠️ Allergies: {allergyList.slice(0, 2).join(", ")}{allergyList.length > 2 ? ` +${allergyList.length - 2}` : ""}
              </span>
            )}
          </p>
        </div>
        {/* Medicine count badge */}
        {medicines.length > 0 && (
          <button onClick={() => setShowRxPanel(!showRxPanel)}
            className="relative flex items-center gap-1.5 bg-blue-600 hover:bg-blue-500 px-3 py-2 rounded-xl text-xs font-bold transition-colors">
            <Pill className="h-3.5 w-3.5" />
            <span>{medicines.length} Rx</span>
            {hasConflict && <span className="absolute -top-1 -right-1 w-2.5 h-2.5 bg-red-500 rounded-full" />}
          </button>
        )}
      </header>

      {/* ── Main layout: Desktop = 3 cols, Mobile = stacked ─────────────────── */}
      <div className="flex-1 flex flex-col lg:flex-row overflow-hidden">

        {/* ────── LEFT: Patient Card (desktop sidebar / mobile strip) ─────── */}
        <div className="lg:w-72 lg:min-h-0 lg:border-r border-slate-800 bg-slate-900
                        lg:overflow-y-auto
                        hidden lg:flex lg:flex-col p-4 gap-4">
          <PatientCard patient={patient} />

          {/* Chief Complaint */}
          <div>
            <label className="text-xs font-bold text-slate-400 uppercase tracking-wider block mb-2">
              Chief Complaint
            </label>
            <textarea
              value={chiefComplaint}
              onChange={(e) => setChiefComplaint(e.target.value)}
              placeholder="e.g. Fever, cough for 3 days"
              rows={3}
              className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white
                         placeholder-slate-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500
                         resize-none transition-colors"
            />
          </div>

          {/* Allergy panel */}
          {allergyList.length > 0 && (
            <div className="bg-amber-950/40 border border-amber-800/50 rounded-xl p-3">
              <p className="text-xs font-bold text-amber-400 uppercase tracking-wider mb-2 flex items-center gap-1">
                <AlertTriangle className="h-3 w-3" /> Known Allergies
              </p>
              <div className="flex flex-wrap gap-1.5">
                {allergyList.map((a) => (
                  <span key={a} className="px-2 py-1 bg-amber-900/60 text-amber-300 text-xs rounded-lg font-medium">
                    {a}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* ────── CENTER: Voice Console ────────────────────────────────────── */}
        <div className="flex-1 flex flex-col items-center justify-between lg:justify-center
                        px-4 py-6 gap-6 overflow-y-auto">

          {/* Mobile: Patient info strip */}
          <div className="lg:hidden w-full">
            <div className="bg-slate-900 rounded-2xl p-4 border border-slate-800">
              <div className="flex items-center justify-between mb-3">
                <div>
                  <p className="font-bold text-white">{patient?.full_name}</p>
                  <p className="text-xs text-slate-400">
                    {patient?.date_of_birth ? `DOB: ${patient.date_of_birth}` : ""}
                    {patient?.blood_group ? ` · 🩸 ${patient.blood_group}` : ""}
                  </p>
                </div>
                {allergyList.length > 0 && (
                  <div className="flex items-center gap-1 bg-amber-900/50 border border-amber-700/50 rounded-lg px-2 py-1">
                    <AlertTriangle className="h-3 w-3 text-amber-400" />
                    <span className="text-xs text-amber-400 font-bold">{allergyList.length} allergy</span>
                  </div>
                )}
              </div>
              {/* Mobile chief complaint */}
              <textarea
                value={chiefComplaint}
                onChange={(e) => setChiefComplaint(e.target.value)}
                placeholder="Chief complaint..."
                rows={2}
                className="w-full bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white
                           placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none transition-colors"
              />
            </div>
          </div>

          {/* Voice status display */}
          <div className="w-full max-w-lg">
            <LiveCaption transcriptStream={liveTranscript} />
          </div>

          {/* ── THE MIC BUTTON — biggest element on screen ────────────────── */}
          <div className="flex flex-col items-center gap-4">
            {/* Outer glow ring when recording */}
            <div className={`relative rounded-full transition-all duration-300
              ${recordingState === "recording" ? "shadow-[0_0_60px_20px_rgba(239,68,68,0.3)]" : ""}`}>
              <button
                id="mic-button"
                onPointerDown={recordingState === "idle" || recordingState === "done" ? startRecording : undefined}
                onPointerUp={recordingState === "recording" ? stopRecording : undefined}
                onPointerLeave={recordingState === "recording" ? stopRecording : undefined}
                onClick={recordingState === "recording" ? stopRecording : undefined}
                disabled={recordingState === "processing" || isParsing}
                className={`
                  relative w-28 h-28 rounded-full flex items-center justify-center
                  transition-all duration-200 active:scale-95 select-none touch-none
                  shadow-2xl
                  ${recordingState === "recording"
                    ? "bg-red-600 hover:bg-red-500 scale-110"
                    : recordingState === "processing" || isParsing
                      ? "bg-slate-700 cursor-not-allowed"
                      : "bg-blue-600 hover:bg-blue-500 cursor-pointer"}
                `}>
                {recordingState === "processing" || isParsing ? (
                  <Loader2 className="h-10 w-10 animate-spin text-white" />
                ) : recordingState === "recording" ? (
                  <Square className="h-10 w-10 text-white fill-white" />
                ) : (
                  <Mic className="h-10 w-10 text-white" />
                )}

                {/* Pulse rings when recording */}
                {recordingState === "recording" && (
                  <>
                    <span className="absolute inset-0 rounded-full bg-red-500 opacity-40 animate-ping" />
                    <span className="absolute -inset-3 rounded-full border-2 border-red-500/40 animate-ping" style={{ animationDelay: "0.3s" }} />
                  </>
                )}
              </button>
            </div>

            <div className="text-center">
              <p className="text-white font-bold text-base">
                {recordingState === "idle" && "Tap to start dictation"}
                {recordingState === "recording" && "Recording... tap to stop"}
                {recordingState === "processing" && "Transcribing speech..."}
                {isParsing && "Parsing medicines..."}
                {recordingState === "done" && !isParsing && "Done! Review below"}
              </p>
              <p className="text-slate-500 text-xs mt-1">
                {recordingState === "idle" && "Speak naturally — 'Amoxicillin 500mg twice daily for 5 days'"}
                {recordingState === "recording" && "Speak clearly — medicines, dosage, duration"}
                {recordingState === "done" && !isParsing && transcript && (
                  <span className="text-slate-400">{transcript.length > 80 ? transcript.slice(0, 80) + "…" : transcript}</span>
                )}
              </p>
            </div>
          </div>

          {/* Action buttons (below mic) */}
          <div className="flex flex-wrap gap-3 justify-center w-full max-w-sm">
            {transcript && (
              <button
                onClick={() => parseTranscript(transcript)}
                disabled={isParsing}
                className="flex items-center gap-2 bg-violet-600 hover:bg-violet-500 px-4 py-3 rounded-xl text-sm font-bold transition-colors disabled:opacity-50">
                <Sparkles className="h-4 w-4" />
                Re-parse
              </button>
            )}
            <button
              onClick={addMedicine}
              className="flex items-center gap-2 bg-slate-700 hover:bg-slate-600 px-4 py-3 rounded-xl text-sm font-bold transition-colors">
              <Plus className="h-4 w-4" />
              Add Medicine
            </button>
            {medicines.length > 0 && (
              <button
                onClick={generatePDF}
                disabled={isGeneratingPDF}
                className="flex items-center gap-2 bg-emerald-600 hover:bg-emerald-500 px-4 py-3 rounded-xl text-sm font-bold transition-colors disabled:opacity-50">
                {isGeneratingPDF ? <Loader2 className="h-4 w-4 animate-spin" /> : <Printer className="h-4 w-4" />}
                {isGeneratingPDF ? "Generating..." : "Generate PDF"}
              </button>
            )}
          </div>

          {/* PDF ready — download / share */}
          {pdfBlob && (
            <div className="w-full max-w-sm bg-emerald-950/50 border border-emerald-800/60 rounded-2xl p-4 flex flex-col gap-3">
              <div className="flex items-center gap-2">
                <CheckCircle className="h-5 w-5 text-emerald-400 shrink-0" />
                <span className="text-emerald-400 font-bold text-sm">Prescription ready</span>
              </div>
              <div className="flex gap-2">
                <button onClick={downloadPDF}
                  className="flex-1 flex items-center justify-center gap-2 bg-emerald-700 hover:bg-emerald-600 py-3 rounded-xl text-sm font-bold transition-colors">
                  <Printer className="h-4 w-4" />
                  Download
                </button>
                <button onClick={sharePDF}
                  className="flex-1 flex items-center justify-center gap-2 bg-blue-700 hover:bg-blue-600 py-3 rounded-xl text-sm font-bold transition-colors">
                  <Share2 className="h-4 w-4" />
                  Share
                </button>
              </div>
              <button onClick={saveAndComplete} disabled={isSaving}
                className="flex items-center justify-center gap-2 bg-slate-700 hover:bg-slate-600 py-2.5 rounded-xl text-sm font-bold transition-colors disabled:opacity-50">
                {isSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle className="h-3.5 w-3.5" />}
                Save & Complete Visit
              </button>
            </div>
          )}
        </div>

        {/* ────── RIGHT: Rx Preview (desktop sidebar / mobile bottom sheet) ─ */}
        {/* Desktop */}
        <div className="hidden lg:flex lg:flex-col lg:w-96 border-l border-slate-800 bg-slate-900 overflow-y-auto">
          <RxPanel
            medicines={medicines}
            allergyStatuses={allergyStatuses}
            onUpdate={updateMedicine}
            onRemove={removeMedicine}
            onAdd={addMedicine}
          />
        </div>

        {/* Mobile bottom sheet */}
        <div className={`lg:hidden fixed inset-x-0 bottom-0 z-30 transition-transform duration-300 ease-in-out
          ${showRxPanel ? "translate-y-0" : "translate-y-full"}`}>
          <div className="bg-slate-900 border-t border-slate-700 rounded-t-3xl shadow-2xl max-h-[75vh] flex flex-col">
            {/* Handle */}
            <div className="flex items-center justify-between px-4 pt-4 pb-2 border-b border-slate-800">
              <div className="flex items-center gap-2">
                <Pill className="h-4 w-4 text-blue-400" />
                <span className="font-bold text-white">Prescription ({medicines.length})</span>
                {hasConflict && <AlertTriangle className="h-4 w-4 text-red-400" />}
              </div>
              <button onClick={() => setShowRxPanel(false)}
                className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-400">
                <ChevronDown className="h-4 w-4" />
              </button>
            </div>
            <div className="overflow-y-auto flex-1">
              <RxPanel
                medicines={medicines}
                allergyStatuses={allergyStatuses}
                onUpdate={updateMedicine}
                onRemove={removeMedicine}
                onAdd={addMedicine}
              />
            </div>
          </div>
        </div>
      </div>

      {/* ── Mobile: floating Rx toggle button ────────────────────────────────── */}
      {medicines.length > 0 && !showRxPanel && (
        <div className="lg:hidden fixed bottom-6 right-4 z-40">
          <button onClick={() => setShowRxPanel(true)}
            className={`relative flex items-center gap-2 px-4 py-3 rounded-2xl text-sm font-bold shadow-2xl transition-all
              ${hasConflict ? "bg-red-600 hover:bg-red-500" : "bg-blue-600 hover:bg-blue-500"}`}>
            <Pill className="h-4 w-4" />
            {medicines.length} Rx
            {hasConflict && <AlertTriangle className="h-3.5 w-3.5" />}
          </button>
        </div>
      )}

      {/* Error state */}
      {error && (
        <div className="fixed bottom-4 left-4 right-4 lg:left-auto lg:right-6 lg:w-96 z-50
                        bg-red-900/90 border border-red-700 rounded-xl px-4 py-3 flex items-start gap-2">
          <AlertTriangle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
          <div className="flex-1 text-xs text-red-300">{error}</div>
          <button onClick={() => setError(null)} className="text-red-400 hover:text-white text-xs font-bold">✕</button>
        </div>
      )}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────────────────────
   PATIENT CARD (desktop sidebar)
──────────────────────────────────────────────────────────────────────────────*/
function PatientCard({ patient }: { patient: any }) {
  if (!patient) return null;
  const age = patient.date_of_birth
    ? Math.floor((Date.now() - new Date(patient.date_of_birth).getTime()) / (1000 * 60 * 60 * 24 * 365.25))
    : null;

  return (
    <div className="bg-slate-800/60 rounded-2xl p-4 border border-slate-700/50">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 rounded-full bg-blue-600/30 border border-blue-500/30 flex items-center justify-center">
          <User className="h-5 w-5 text-blue-400" />
        </div>
        <div>
          <p className="font-bold text-white text-sm">{patient.full_name}</p>
          <p className="text-xs text-slate-400">
            {age ? `${age} yrs` : ""}{patient.gender ? ` · ${patient.gender}` : ""}
          </p>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 text-xs">
        {patient.blood_group && (
          <div className="flex items-center gap-1.5 text-red-400">
            <Droplets className="h-3.5 w-3.5" />
            <span className="font-bold">{patient.blood_group}</span>
          </div>
        )}
        {patient.phone && (
          <div className="flex items-center gap-1.5 text-slate-400">
            <Phone className="h-3.5 w-3.5" />
            <span>{patient.phone}</span>
          </div>
        )}
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────────────────────
   RX PANEL — shared between desktop sidebar and mobile bottom sheet
──────────────────────────────────────────────────────────────────────────────*/
function RxPanel({
  medicines, allergyStatuses, onUpdate, onRemove, onAdd
}: {
  medicines: Medicine[];
  allergyStatuses: Record<string, AllergyStatus>;
  onUpdate: (idx: number, field: keyof Medicine, value: string) => void;
  onRemove: (idx: number) => void;
  onAdd: () => void;
}) {
  return (
    <div className="p-4 flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
          <FileText className="h-3.5 w-3.5 text-blue-400" />
          Medicines
        </h2>
        <button onClick={onAdd}
          className="flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300 font-bold transition-colors">
          <Plus className="h-3.5 w-3.5" /> Add
        </button>
      </div>

      {medicines.length === 0 ? (
        <div className="text-center py-8 text-slate-500 text-sm">
          <Pill className="h-8 w-8 mx-auto mb-2 opacity-30" />
          <p>No medicines yet</p>
          <p className="text-xs mt-1">Start speaking or add manually</p>
        </div>
      ) : (
        medicines.map((med, idx) => {
          const status = allergyStatuses[med.name];
          const isConflict = status?.has_conflict;
          const freq = parseFrequency(med.frequency);

          return (
            <div key={idx}
              className={`rounded-xl border p-3 transition-colors
                ${isConflict
                  ? "border-red-600/60 bg-red-950/40"
                  : "border-slate-700/60 bg-slate-800/40"}`}>

              {/* Allergy conflict banner */}
              {isConflict && (
                <div className="flex items-center gap-1.5 text-xs text-red-400 font-bold mb-2
                                bg-red-900/50 border border-red-800/50 rounded-lg px-2 py-1.5">
                  <AlertTriangle className="h-3 w-3 shrink-0" />
                  {status?.conflict_details}
                </div>
              )}

              <div className="flex items-start gap-2">
                {/* Status indicator */}
                <div className={`mt-1 w-2 h-2 rounded-full shrink-0
                  ${isConflict ? "bg-red-500" : status?.allergy_data_present ? "bg-emerald-500" : "bg-slate-600"}`} />

                <div className="flex-1 min-w-0 space-y-2">
                  {/* Name + strength row */}
                  <div className="flex gap-2">
                    <input
                      value={med.name}
                      onChange={(e) => onUpdate(idx, "name", e.target.value)}
                      placeholder="Medicine name"
                      className="flex-1 bg-slate-700/80 border border-slate-600 rounded-lg px-2.5 py-1.5 text-xs font-bold text-white
                                 placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors"
                    />
                    <input
                      value={med.strength}
                      onChange={(e) => onUpdate(idx, "strength", e.target.value)}
                      placeholder="500mg"
                      className="w-20 bg-slate-700/80 border border-slate-600 rounded-lg px-2.5 py-1.5 text-xs text-white
                                 placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors"
                    />
                  </div>

                  {/* Frequency row */}
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-slate-500 w-8">Freq</span>
                    {[
                      { label: "M", key: "morn", val: freq.morn },
                      { label: "A", key: "aft", val: freq.aft },
                      { label: "N", key: "night", val: freq.night },
                    ].map(({ label, key, val }) => (
                      <button key={key}
                        onClick={() => onUpdate(idx, "frequency",
                          fmtFreq(
                            key === "morn" ? !val : freq.morn,
                            key === "aft" ? !val : freq.aft,
                            key === "night" ? !val : freq.night
                          ))}
                        className={`w-8 h-7 rounded-lg text-xs font-bold transition-colors
                          ${val ? "bg-blue-600 text-white" : "bg-slate-700 text-slate-400 hover:bg-slate-600"}`}>
                        {label}
                      </button>
                    ))}
                    <input
                      value={med.duration}
                      onChange={(e) => onUpdate(idx, "duration", e.target.value)}
                      placeholder="5 days"
                      className="flex-1 bg-slate-700/80 border border-slate-600 rounded-lg px-2 py-1.5 text-xs text-white
                                 placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors"
                    />
                  </div>

                  {/* Instructions */}
                  <input
                    value={med.instructions || ""}
                    onChange={(e) => onUpdate(idx, "instructions", e.target.value)}
                    placeholder="Instructions (e.g. after food)"
                    className="w-full bg-slate-700/80 border border-slate-600 rounded-lg px-2.5 py-1.5 text-xs text-slate-300
                               placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors"
                  />
                </div>

                <button onClick={() => onRemove(idx)}
                  className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-red-900/30 transition-colors shrink-0">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          );
        })
      )}
    </div>
  );
}
