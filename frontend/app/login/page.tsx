"use client";

import React, { useState } from "react";
import { api } from "@/lib/api";
import { Lock, Mail, Activity, ArrowRight } from "lucide-react";
import Link from "next/link";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);

    try {
      const response = await api.login(email, password);
      if (response.role === "Doctor") {
        window.location.href = "/doctor";
      } else if (response.role === "Reception") {
        window.location.href = "/reception";
      } else if (response.role === "Admin") {
        window.location.href = "/admin";
      }
    } catch (err: any) {
      setError(err.message || "Failed to log in. Please check your credentials.");
    } finally {
      setLoading(false);
    }
  };

  const handleQuickFill = (role: "doctor" | "reception" | "admin") => {
    if (role === "doctor") {
      setEmail("doctor@hospital.com");
      setPassword("Password123");
    } else if (role === "reception") {
      setEmail("reception@hospital.com");
      setPassword("Password123");
    } else if (role === "admin") {
      setEmail("admin@hospital.com");
      setPassword("Password123");
    }
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4 antialiased text-[#111827]" style={{ fontFamily: "'Inter', sans-serif" }}>

      <div className="w-full max-w-md bg-white border border-[#E5E7EB] rounded-2xl shadow-sm overflow-hidden p-8 z-10">
        <div className="text-center mb-8">
          <div className="inline-flex p-3 bg-blue-50 border border-blue-100 rounded-2xl mb-4">
            <Activity className="h-7 w-7 text-[#2563EB] animate-pulse" />
          </div>
          <h1 className="text-xl font-bold tracking-tight text-[#111827] uppercase">MetroVoice AI</h1>
          <p className="text-xs text-[#6B7280] mt-1 font-semibold uppercase tracking-wider">Voice-to-Prescription</p>
        </div>

        {error && (
          <div className="bg-red-50 border border-red-100 text-[#DC2626] text-xs px-4 py-3 rounded-xl mb-6 text-center font-bold">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-5 text-xs">
          <div>
            <label className="block text-[10px] font-bold text-[#6B7280] uppercase tracking-wider mb-2">
              Email Address
            </label>
            <div className="relative">
              <span className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                <Mail className="h-4 w-4 text-[#6B7280]" />
              </span>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="block w-full pl-10 pr-3.5 py-3 bg-[#F8FAFC] border border-[#E5E7EB] focus:border-[#2563EB] focus:ring-1 focus:ring-[#2563EB] rounded-xl text-xs text-[#111827] placeholder-[#6B7280] focus:outline-none transition-colors font-semibold"
                placeholder="doctor@hospital.com"
              />
            </div>
          </div>

          <div>
            <label className="block text-[10px] font-bold text-[#6B7280] uppercase tracking-wider mb-2">
              Password
            </label>
            <div className="relative">
              <span className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                <Lock className="h-4 w-4 text-[#6B7280]" />
              </span>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="block w-full pl-10 pr-3.5 py-3 bg-[#F8FAFC] border border-[#E5E7EB] focus:border-[#2563EB] focus:ring-1 focus:ring-[#2563EB] rounded-xl text-xs text-[#111827] placeholder-[#6B7280] focus:outline-none transition-colors"
                placeholder="••••••••"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 bg-[#2563EB] hover:bg-blue-700 text-white rounded-xl text-xs font-bold shadow-sm focus:outline-none transition-all active:scale-95 cursor-pointer disabled:opacity-50"
          >
            {loading ? "Authenticating session..." : "Login to Workspace"}
          </button>
        </form>

        {/* Test Credentials Panel */}
        <div className="mt-6 pt-5 border-t border-[#E5E7EB]">
          <p className="text-[10px] font-bold text-[#6B7280] uppercase tracking-wider text-center mb-3">
            🔑 Quick Fill — Test Credentials
          </p>
          <div className="grid grid-cols-3 gap-2">
            {[
              { role: "doctor" as const, label: "Doctor", color: "bg-blue-50 hover:bg-blue-100 border-blue-200 text-blue-700" },
              { role: "reception" as const, label: "Reception", color: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-700" },
              { role: "admin" as const, label: "Admin", color: "bg-purple-50 hover:bg-purple-100 border-purple-200 text-purple-700" },
            ].map(({ role, label, color }) => (
              <button
                key={role}
                type="button"
                onClick={() => handleQuickFill(role)}
                className={`py-2 px-1 border rounded-xl text-[10px] font-bold uppercase tracking-wider transition-all active:scale-95 cursor-pointer ${color}`}
              >
                {label}
              </button>
            ))}
          </div>
          <p className="text-[9px] text-[#9CA3AF] text-center mt-2">Password for all: <span className="font-mono font-bold">Password123</span></p>
        </div>

        <div className="mt-5 pt-5 border-t border-[#E5E7EB] text-center">
          <p className="text-sm text-[#6B7280]">
            New doctor?{" "}
            <Link href="/signup"
              className="text-[#2563EB] font-bold hover:underline inline-flex items-center gap-1">
              Sign up free <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
