#!/usr/bin/env python3
"""Test MIMO API connection."""

import os
import sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from openai import OpenAI

def test_mimo_connection():
    """Test MIMO API with official example."""
    run_live = str(os.getenv("RUN_LIVE_LLM_TESTS", "")).strip().lower() in {"1", "true", "yes"}
    if not run_live:
        pytest.skip("Set RUN_LIVE_LLM_TESTS=1 to enable live MIMO API connectivity test.")

    print("Testing MIMO API connection...")
    
    api_key = os.getenv("MIMO_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        pytest.skip("No API key found (MIMO_API_KEY or OPENAI_API_KEY).")
    
    print(f"API Key: {api_key[:10]}...")
    print(f"Base URL: https://api.xiaomimimo.com/v1")
    
    client = OpenAI(
        api_key=api_key,
        base_url="https://api.xiaomimimo.com/v1"
    )
    
    try:
        completion = client.chat.completions.create(
            model="mimo-v2-flash",
            messages=[
                {
                    "role": "system",
                    "content": "You are MiMo, an AI assistant developed by Xiaomi."
                },
                {
                    "role": "user",
                    "content": "Say hello in one sentence."
                }
            ],
            max_completion_tokens=100,
            temperature=0.3,
        )
        
        print(f"\n✓ MIMO API Connected!")
        print(f"Response: {completion.choices[0].message.content}")
        return
        
    except Exception as e:
        pytest.fail(f"MIMO API connectivity test failed: {e}")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
