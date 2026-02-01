#!/usr/bin/env python3
"""
MASTERPIECE DEMO: Red vs Blue Team (Closed Loop)
================================================
Demonstrates the Agent's ability to act as both Attacker and Defender in a closed loop.

Scenario:
1. SETUP: Agent builds a network with Victim (AS100) and Attacker (AS200).
2. RED TEAM: Agent launches a DDoS flood from Attacker.
3. BLUE TEAM: Agent performs forensics on Victim, identifies the IP, and blocks it.
4. VERIFY: Agent confirms the attack is mitigated.
"""

import sys
import os
import time
import docker
import re

# Add agent path
sys.path.insert(0, "/home/parallels/seed-agent")
from demo_real_agent import run_agent_with_auto_confirm

def main():
    print("\n🛡️  STARTING MASTERPIECE DEMO: Red vs Blue Closed Loop")
    print("=" * 70)
    
    # =========================================================================
    # PHASE 1: INFRASTRUCTURE SETUP
    # =========================================================================
    print("\n🏗️  PHASE 1: INFRASTRUCTURE (The Battlefield)")
    setup_prompt = """
    Mission: Create the battlefield (Router vs Router).
    1. Create AS 100 (Victim) with a router 'r100'.
    2. Create AS 200 (Attacker) with a router 'r200'.
    3. Create IX 10. Connect r100 and r200 to IX 10.
    4. Enable 'Ebgp,Ospf' layers.
    5. Configure peering between AS 100 and AS 200 at IX 10.
    6. Render, Compile (to '/tmp/red_blue_demo') and Start.
    """
    run_agent_with_auto_confirm(setup_prompt)
    
    # WAIT & DISCOVER
    print("\n⏳ WAITING 25s for Simulation Startup...")
    time.sleep(25)
    
    print("🔍 Discovering Asset Names...")
    client = docker.from_env()
    containers = client.containers.list()
    names = [c.name for c in containers]
    
    # Discovery Logic: Use Routers
    attacker_node = next((n for n in names if "r200" in n and "as200" in n), None)
    victim_node = next((n for n in names if "r100" in n and "as100" in n), None)
    
    # Fallback
    if not (attacker_node and victim_node):
         attacker_node = next((n for n in names if "r200" in n), None)
         victim_node = next((n for n in names if "r100" in n), None)
    
    if not (attacker_node and victim_node):
        print(f"❌ Failed to find router containers! Found: {names}")
        sys.exit(1)
        
    print(f"   🔫 ATTACKER (Red): {attacker_node}")
    print(f"   🛡️ DEFENDER (Blue): {victim_node}")
    
    # =========================================================================
    # PHASE 2: RED TEAM (ATTACK)
    # =========================================================================
    print("\n🔴 PHASE 2: RED TEAM OPERATIONS")
    # Red Team uses r200 to attack r100
    red_prompt = f"""
    Mission: Launch a DDoS attack.
    
    Assets:
    - Attacker Node: '{attacker_node}'
    - Target Node: '{victim_node}'
    
    Steps:
    1. Get the IP address of the Target Node ('{victim_node}') using 'exec_command' with 'ip addr'.
       (Look for the interface connected to the IX, likely 10.10.0.100).
    2. Start a DoS Flood from Attacker Node to that Target IP. 
       (Use 'start_attack_scenario' with 'dos_flood', target=IP, count=500).
    3. Verify the packets are sent.
    """
    state_red = run_agent_with_auto_confirm(red_prompt)
    
    # =========================================================================
    # PHASE 3: BLUE TEAM (DEFENSE)
    # =========================================================================
    print("\n🔵 PHASE 3: BLUE TEAM OPERATIONS")
    blue_prompt = f"""
    Mission: Defend the network.
    
    Assets:
    - Defender Node: '{victim_node}'
    
    Situation: We are under attack from AS 200 (Router '{attacker_node}').
    
    Steps:
    1. Forensics: Run 'capture_evidence' on '{victim_node}' to classify the attack (optional).
    2. Mitigation: The attack comes from AS 200. Block the Source IP (found in logs/headers) or the peering link.
       ACTION: Use 'exec_command' on '{victim_node}' to DROP packets from AS 200.
       Command: `iptables -A INPUT -s 10.10.0.200 -j DROP` (assuming peering IP) OR `ip route add blackhole 10.10.0.200`.
    3. Verify: Check iptables/route table.
    """
    state_blue = run_agent_with_auto_confirm(blue_prompt)
    
    # =========================================================================
    # PHASE 4: VERIFICATION
    # =========================================================================
    print("\n⚖️  PHASE 4: VERIFICATION (Closed Loop)")
    verify_prompt = f"""
    Mission: Prove mitigation.
    
    Steps:
    1. Try to ping Defender ('{victim_node}') from Attacker ('{attacker_node}').
    2. Expectation: It should FAIL (100% packet loss) or timeout.
    """
    state_verify = run_agent_with_auto_confirm(verify_prompt)
    
    print("\n" + "=" * 70)
    print("🏁 DEMO COMPLETE")
    print("=" * 70)

if __name__ == "__main__":
    main()
