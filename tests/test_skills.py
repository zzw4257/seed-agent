"""Tests for skill loader and renderer."""

import pytest
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.skills import load_skill, render_to_plan_steps, get_loader


class TestSkillLoader:
    """Tests for skill loading."""
    
    def test_load_core_skill(self):
        """Test loading a core skill."""
        skill = load_skill("create_as")
        assert skill is not None
        assert skill.name == "create_as"
        assert skill.level == "core"
        assert len(skill.parameters) == 1
        assert skill.parameters[0].name == "asn"
    
    def test_load_pattern_skill(self):
        """Test loading a pattern skill."""
        skill = load_skill("stub_as")
        assert skill is not None
        assert skill.level == "pattern"
        assert len(skill.steps) == 4  # create_as, router, host, connect
    
    def test_load_scenario_skill(self):
        """Test loading a scenario skill."""
        skill = load_skill("simple_topology")
        assert skill is not None
        assert skill.level == "scenario"
        assert len(skill.steps) > 10  # Complex scenario
    
    def test_list_skills(self):
        """Test listing all skills."""
        loader = get_loader()
        skills = loader.list_skills()
        assert "core" in skills
        assert "patterns" in skills
        assert "scenarios" in skills
        assert "create_as" in skills["core"]


class TestSkillRenderer:
    """Tests for skill rendering."""
    
    def test_render_create_as(self):
        """Test rendering create_as skill."""
        skill = load_skill("create_as")
        steps = render_to_plan_steps(skill, {"asn": 100})
        
        assert len(steps) == 1
        assert steps[0] == 'create_as(100)'
    
    def test_render_stub_as(self):
        """Test rendering stub_as pattern."""
        skill = load_skill("stub_as")
        steps = render_to_plan_steps(skill, {"asn": 150})
        
        assert len(steps) == 4
        assert 'create_as(150)' in steps[0]
        assert 'r150' in steps[1]  # router name
        assert 'h150' in steps[2]  # host name
        assert 'connect_nodes' in steps[3]
    
    def test_render_with_custom_prefix(self):
        """Test rendering with custom parameter."""
        skill = load_skill("stub_as")
        steps = render_to_plan_steps(skill, {
            "asn": 200,
            "router_prefix": "router",
            "host_prefix": "host"
        })
        
        assert 'router200' in steps[1]
        assert 'host200' in steps[2]
    
    def test_render_scenario(self):
        """Test rendering complete scenario."""
        skill = load_skill("simple_topology")
        steps = render_to_plan_steps(skill, {})  # Uses defaults
        
        # Should have many steps for complete topology
        assert len(steps) >= 14
        assert any('enable_routing_layers' in s for s in steps)
        assert any('render_simulation' in s for s in steps)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
