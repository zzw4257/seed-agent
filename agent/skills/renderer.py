"""Skill renderer with Jinja2 template support."""

from typing import Dict, Any, List
from jinja2 import Template, Environment, BaseLoader
from .loader import Skill, SkillStep


class SkillRenderer:
    """Render skill templates with parameter substitution."""
    
    def __init__(self):
        """Initialize renderer."""
        self.env = Environment(loader=BaseLoader())
        
    def render_step(self, step: SkillStep, params: Dict[str, Any]) -> Dict[str, Any]:
        """Render a single step with parameters.
        
        Args:
            step: The skill step to render.
            params: Parameter values to substitute.
            
        Returns:
            Dict with 'tool' and 'args' ready for execution.
        """
        rendered_args = {}
        for key, value in step.args.items():
            if isinstance(value, str) and "{{" in value:
                # Jinja2 template
                template = self.env.from_string(value)
                rendered = template.render(**params)
                # Try to convert to appropriate type
                try:
                    rendered_args[key] = int(rendered)
                except ValueError:
                    rendered_args[key] = rendered
            else:
                rendered_args[key] = value
        
        return {
            "tool": step.tool,
            "args": rendered_args,
        }
    
    def render_skill(self, skill: Skill, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Render all steps in a skill.
        
        Args:
            skill: The skill to render.
            params: Parameter values.
            
        Returns:
            List of rendered steps ready for execution.
        """
        # Apply defaults for missing params
        full_params = {}
        for p in skill.parameters:
            if p.name in params:
                full_params[p.name] = params[p.name]
            elif p.default is not None:
                full_params[p.name] = p.default
            elif p.required:
                raise ValueError(f"Missing required parameter: {p.name}")
        
        # Render each step
        rendered_steps = []
        for step in skill.steps:
            # Check condition if present
            if step.condition:
                template = self.env.from_string(step.condition)
                if not template.render(**full_params).strip().lower() in ("true", "1", "yes"):
                    continue
            
            rendered_steps.append(self.render_step(step, full_params))
        
        return rendered_steps
    
    def render_to_plan_steps(self, skill: Skill, params: Dict[str, Any]) -> List[str]:
        """Render skill to plan step strings (for executor).
        
        Args:
            skill: The skill to render.
            params: Parameter values.
            
        Returns:
            List of step strings like "create_as(100)"
        """
        rendered = self.render_skill(skill, params)
        
        plan_steps = []
        for step in rendered:
            tool = step["tool"]
            args = step["args"]
            
            # Format arguments
            arg_strs = []
            for v in args.values():
                if isinstance(v, str):
                    arg_strs.append(f'"{v}"')
                else:
                    arg_strs.append(str(v))
            
            plan_steps.append(f"{tool}({', '.join(arg_strs)})")
        
        return plan_steps


# Singleton renderer
_renderer = SkillRenderer()


def render_skill(skill: Skill, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Convenience function to render a skill."""
    return _renderer.render_skill(skill, params)


def render_to_plan_steps(skill: Skill, params: Dict[str, Any]) -> List[str]:
    """Convenience function to render skill to plan steps."""
    return _renderer.render_to_plan_steps(skill, params)
