@echo off
rem 11/27 A2 + R-min: same as run_agent_v3_keep6_proc.cmd plus AGENT_RMIN=1. ASCII only.
cd /d C:\dev\rag-league-handoff\cmp
set "LAB_REPO=C:\dev\rag-agent-teamN-latest"
set "LAB_WORK=labdata_latest"
set "AGENT_DATASET=v3"
set "AGENT_N3=1"
set "AGENT_N3C=1"
set "AGENT_N5=1"
set "AGENT_KEEP=6"
set "AGENT_MAXOUT=1600"
set "AGENT_NO_TEMP=1"
set "AGENT_SCOPE_GUARD=1"
set "AGENT_PROC=1"
set "AGENT_RMIN=1"
set "AGENT_PORT=8001"
set "PYTHONIOENCODING=utf-8"
C:\dev\rag-agent-teamN\.venv\Scripts\python.exe -u local_agent.py
