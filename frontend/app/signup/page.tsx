"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { Activity, User, Mail, Lock, Stethoscope, Hash, Phone, ArrowLeft, CheckCircle } from "lucide-react";

export default function SignupPage() {
  const router = useRouter();
  const [form, setForm] = useState({
    full_name: "", email: "", password: "", confirmPassword: "",
    specialization: "", license_number: "", phone: "",
  });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const set = (field: string, value: string) => setForm((f) => ({ ...f, [field]: value }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (form.password !== form.confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    if (form.password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }

    setLoading(true);
    try {
      const res = await fetch("/api/v1/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: form.full_name,
          email: form.email,
          password: form.password,
          specialization: form.specialization,
          license_number: form.license_number,
          phone: form.phone,
        }),
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Registration failed.");

      // Auto-login
      localStorage.setItem("access_token", data.access_token);
      localStorage.setItem("refresh_token", data.refresh_token);
      localStorage.setItem("role", data.role);
      router.push("/doctor");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const specializations = [
    "General Medicine", "Cardiology", "Pediatrics", "Orthopedics",
    "Dermatology", "ENT", "Neurology", "Gynecology", "Psychiatry",
    "Ophthalmology", "Dentistry", "Other",
  ];

  const Field = ({ icon: Icon, label, id, type = "text", placeholder, value, onChange, autoComplete }: any) => (
    <div>
      <label htmlFor={id} className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-1.5">
        {label}
      </label>
      <div className="relative">
        <span className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
          <Icon className="h-4 w-4 text-slate-500" />
        </span>
        <input
          id={id}
          type={type}
          value={value}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange(e.target.value)}
          autoComplete={autoComplete}
          required
          placeholder={placeholder}
          className="block w-full pl-10 pr-3.5 py-3 bg-slate-800 border border-slate-700
                     focus:border-blue-500 focus:ring-1 focus:ring-blue-500
                     rounded-xl text-sm text-white placeholder-slate-500
                     focus:outline-none transition-colors"
        />
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center p-4"
      style={{ fontFamily: "'Inter', sans-serif" }}>

      <div className="w-full max-w-md">
        {/* Back link */}
        <button onClick={() => router.push("/login")}
          className="flex items-center gap-1.5 text-slate-500 hover:text-slate-300 text-sm mb-6 transition-colors">
          <ArrowLeft className="h-4 w-4" />
          Back to login
        </button>

        <div className="bg-slate-900 border border-slate-800 rounded-2xl shadow-2xl overflow-hidden">
          {/* Header */}
          <div className="bg-gradient-to-r from-blue-600 to-violet-600 p-6 text-center">
            <div className="inline-flex p-3 bg-white/10 rounded-2xl mb-3">
              <Activity className="h-7 w-7 text-white" />
            </div>
            <h1 className="text-xl font-bold text-white">Create Your Account</h1>
            <p className="text-blue-200 text-xs mt-1">MetroVoice AI — Voice-to-Prescription</p>
          </div>

          <div className="p-6">
            {error && (
              <div className="bg-red-950/50 border border-red-800/60 text-red-400 text-xs
                              px-4 py-3 rounded-xl mb-5 font-medium">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <Field icon={User} id="full_name" label="Full Name"
                placeholder="Dr. Priya Sharma"
                value={form.full_name} onChange={(v: string) => set("full_name", v)}
                autoComplete="name" />

              <Field icon={Mail} id="email" label="Email Address" type="email"
                placeholder="doctor@clinic.com"
                value={form.email} onChange={(v: string) => set("email", v)}
                autoComplete="email" />

              <div>
                <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-1.5">
                  Specialization
                </label>
                <div className="relative">
                  <Stethoscope className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                  <select
                    value={form.specialization}
                    onChange={(e) => set("specialization", e.target.value)}
                    required
                    className="block w-full pl-10 pr-3.5 py-3 bg-slate-800 border border-slate-700
                               focus:border-blue-500 focus:ring-1 focus:ring-blue-500
                               rounded-xl text-sm text-white focus:outline-none transition-colors appearance-none">
                    <option value="" disabled>Select specialization</option>
                    {specializations.map((s) => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <Field icon={Hash} id="license_number" label="License No."
                  placeholder="MCI-123456"
                  value={form.license_number} onChange={(v: string) => set("license_number", v)} />

                <Field icon={Phone} id="phone" label="Phone" type="tel"
                  placeholder="+91 98765 43210"
                  value={form.phone} onChange={(v: string) => set("phone", v)}
                  autoComplete="tel" />
              </div>

              <Field icon={Lock} id="password" label="Password" type="password"
                placeholder="Min. 8 characters"
                value={form.password} onChange={(v: string) => set("password", v)}
                autoComplete="new-password" />

              <Field icon={Lock} id="confirm_password" label="Confirm Password" type="password"
                placeholder="Repeat password"
                value={form.confirmPassword} onChange={(v: string) => set("confirmPassword", v)}
                autoComplete="new-password" />

              <button
                type="submit"
                disabled={loading}
                id="signup-submit"
                className="w-full py-3.5 bg-gradient-to-r from-blue-600 to-violet-600
                           hover:from-blue-500 hover:to-violet-500
                           text-white rounded-xl text-sm font-bold shadow-lg
                           focus:outline-none transition-all active:scale-95
                           disabled:opacity-50 disabled:cursor-not-allowed mt-2">
                {loading ? "Creating account..." : "Create Account & Start"}
              </button>
            </form>

            <div className="mt-5 pt-5 border-t border-slate-800 flex flex-col gap-2">
              <div className="flex items-start gap-2 text-xs text-slate-500">
                <CheckCircle className="h-3.5 w-3.5 text-emerald-500 shrink-0 mt-0.5" />
                No credit card required. Start for free.
              </div>
              <div className="flex items-start gap-2 text-xs text-slate-500">
                <CheckCircle className="h-3.5 w-3.5 text-emerald-500 shrink-0 mt-0.5" />
                Patient data encrypted with AES-256.
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
