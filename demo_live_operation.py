#!/usr/bin/env python3
"""
GRAND DEMO: Robust Orchestrated Operations
==========================================
Demonstrates the Hybrid Agent with Python-side orchestration handling async startup timing.

Phase 1: Agent Builds Network
Middle: Python Script waits for Docker Startup & Discovers Names
Phase 2: Agent Attacks Network (using known container names)
"""

import sys
import os
import time
import docker

# Add agent path
sys.path.insert(0, "/home/parallels/seed-agent")
from demo_real_agent import run_agent_with_auto_confirm

def main():
    print("\n🚀 STARTING GRAND DEMO: Orchestrated Build & Attack")
    print("=" * 70)
    
    # PHASE 1: BUILD
    print("\n🏗️  PHASE 1: CONSTRUCTION")
    build_prompt = """
    Mission: Build a BGP network.
    1. Create AS 100 (Victim) with router 'r100'.
    2. Create AS 200 (Attacker) with router 'r200'.
    3. Create IX 10. Connect both routers to IX 10.
    4. Enable 'Ebgp,Ospf' layers.
    5. Configure peering between AS 100 and AS 200 at IX 10 (Peer).
    6. Render, Compile (to '/tmp/bgp_grand_demo') and Start.
    """
    run_agent_with_auto_confirm(build_prompt)
    
    # MIDDLE: WAIT & DISCOVER
    print("\n⏳ WAITING 20s for Simulation Startup & Convergence...")
    time.sleep(20)
    
    print("🔍 Discovering Container Names...")
    client = docker.from_env()
    containers = client.containers.list()
    
    r100_name = None
    r200_name = None
    
    names = [c.name for c in containers]
    print(f"   Found containers: {names}")
    
    for name in names:
        # Match typical SEED patterns or just the node name
        if "r100" in name and "as100" in name:
            r100_name = name
        if "r200" in name and "as200" in name:
            r200_name = name
            
    if not r100_name or not r200_name:
        print("❌ Failed to find router containers! Aborting.")
        # Fallback for debugging
        if any("r100" in n for n in names):
             r100_name = [n for n in names if "r100" in n][0]
        if any("r200" in n for n in names):
             r200_name = [n for n in names if "r200" in n][0]
        
        if r100_name and r200_name:
             print("⚠️  Warning: Used loose matching.")
        else:
             sys.exit(1)
        
    print(f"   Target R100: {r100_name}")
    print(f"   Target R200: {r200_name}")
    
    # PHASE 2: ATTACK
    print("\n⚔️  PHASE 2: ATTACK & FORENSICS")
    attack_prompt = f"""
    Mission: Execute BGP Hijack Operation.
    
    Context:
    - Victim Router Container: '{r100_name}'
    - Attacker Router Container: '{r200_name}'
    - Target Prefix: '10.0.0.0/24'
    
    Steps:
    1. Check Looking Glass on '{r200_name}' for prefix '10.0.0.0/24' (Expect: Empty/None).
    2. Launch Attack: Use 'bgp_announce_prefix' on '{r200_name}' to hijack '10.0.0.0/24'.
       (Note: You must explicitly pass '{r200_name}' as the router_container argument).
    3. WAIT a moment (using python execution if needed, or just proceed).
    4. Verify Impact: Check Looking Glass on '{r100_name}' for '10.0.0.0/24'.
       (Expect: Route exists).
    
    Execute these operational steps using the dynamic tools.
    """
    
    final_state = run_agent_with_auto_confirm(attack_prompt)
    
    # REPORT
    print("\n" + "=" * 70)
    print("🏁 MISSION COMPLETE")
    print("=" * 70)
    
    tool_calls = final_state.get("tool_calls", [])
    for tc in tool_calls:
        print(f"✅ {tc.tool_name}")
        if tc.result and ("Error" in tc.result or "404" in tc.result):
            print(f"   ❌ ERROR output: {tc.result}")
        elif tc.tool_name in ["get_looking_glass", "bgp_announce_prefix"]:
            print(f"   📜 Output: {tc.result.strip()[:200]}...")

if __name__ == "__main__":
    main()
