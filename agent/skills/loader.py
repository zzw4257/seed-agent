"""Skill loader for YAML-based skill templates."""

import os
import yaml
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field


@dataclass
class SkillStep:
    """A single step in a skill."""
    tool: str
    args: Dict[str, Any]
    condition: Optional[str] = None


@dataclass
class SkillParameter:
    """A skill parameter definition."""
    name: str
    type: str = "string"
    required: bool = True
    default: Any = None
    description: str = ""


@dataclass
class Skill:
    """A loaded skill template."""
    name: str
    description: str
    level: str  # core, pattern, scenario, tutorial
    parameters: List[SkillParameter]
    steps: List[SkillStep]
    file_path: str = ""
    
    def get_required_params(self) -> List[str]:
        """Get names of required parameters."""
        return [p.name for p in self.parameters if p.required]


class SkillLoader:
    """Loader for skill YAML files."""
    
    def __init__(self, skills_dir: str = None):
        """Initialize skill loader.
        
        Args:
            skills_dir: Path to skills directory.
        """
        self.skills_dir = skills_dir or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "skills"
        )
        self._cache: Dict[str, Skill] = {}
        
    def load_skill(self, name: str) -> Optional[Skill]:
        """Load a skill by name.
        
        Searches in: core/, patterns/, scenarios/, tutorials/
        
        Args:
            name: Skill name (without .yaml extension)
            
        Returns:
            Loaded Skill or None if not found.
        """
        if name in self._cache:
            return self._cache[name]
        
        # Search in all level directories
        for level in ["core", "patterns", "scenarios", "tutorials"]:
            path = os.path.join(self.skills_dir, level, f"{name}.yaml")
            if os.path.exists(path):
                skill = self._load_from_file(path)
                if skill:
                    self._cache[name] = skill
                    return skill
        
        return None
    
    def _load_from_file(self, path: str) -> Optional[Skill]:
        """Load skill from YAML file."""
        try:
            with open(path, 'r') as f:
                data = yaml.safe_load(f)
            
            # Parse parameters
            parameters = []
            for p in data.get("parameters", []):
                if isinstance(p, str):
                    parameters.append(SkillParameter(name=p))
                else:
                    parameters.append(SkillParameter(
                        name=p["name"],
                        type=p.get("type", "string"),
                        required=p.get("required", True),
                        default=p.get("default"),
                        description=p.get("description", ""),
                    ))
            
            # Parse steps
            steps = []
            for s in data.get("steps", []):
                steps.append(SkillStep(
                    tool=s["tool"],
                    args=s.get("args", {}),
                    condition=s.get("condition"),
                ))
            
            return Skill(
                name=data.get("name", os.path.basename(path).replace(".yaml", "")),
                description=data.get("description", ""),
                level=data.get("level", self._infer_level(path)),
                parameters=parameters,
                steps=steps,
                file_path=path,
            )
        except Exception as e:
            print(f"Error loading skill from {path}: {e}")
            return None
    
    def _infer_level(self, path: str) -> str:
        """Infer skill level from path."""
        for level in ["core", "patterns", "scenarios", "tutorials"]:
            if f"/{level}/" in path:
                return level
        return "unknown"
    
    def list_skills(self) -> Dict[str, List[str]]:
        """List all available skills by level."""
        result = {}
        for level in ["core", "patterns", "scenarios", "tutorials"]:
            level_dir = os.path.join(self.skills_dir, level)
            if os.path.isdir(level_dir):
                skills = [f.replace(".yaml", "") for f in os.listdir(level_dir) if f.endswith(".yaml")]
                if skills:
                    result[level] = skills
        return result
    
    def get_skill_descriptions(self) -> str:
        """Get formatted skill descriptions for LLM prompt."""
        lines = ["Available Skills:\n"]
        for level, skills in self.list_skills().items():
            lines.append(f"\n## {level.title()}")
            for name in skills:
                skill = self.load_skill(name)
                if skill:
                    params = ", ".join(skill.get_required_params())
                    lines.append(f"- **{name}**({params}): {skill.description}")
        return "\n".join(lines)


# Singleton loader
_loader: Optional[SkillLoader] = None


def get_loader() -> SkillLoader:
    """Get or create singleton skill loader."""
    global _loader
    if _loader is None:
        _loader = SkillLoader()
    return _loader


def load_skill(name: str) -> Optional[Skill]:
    """Convenience function to load a skill."""
    return get_loader().load_skill(name)
