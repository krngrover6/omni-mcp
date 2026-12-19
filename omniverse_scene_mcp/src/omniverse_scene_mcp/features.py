"""Allowlisted adapters for the handoff modules; no Kit or USD imports at module import.

Each entry names one reviewed function, never a caller-supplied module. The same
adapter is used by MCP and Kit RPC so dry-run coercion cannot diverge.
"""
from __future__ import annotations

import importlib
import inspect
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Feature:
    module: str
    function: str
    location: str = "stage"  # stage = pure pxr, kit = main-thread runtime, local = router-only
    mutates: bool = False
    group: str = "Live insight"


FEATURES: dict[str, Feature] = {}


def _add(module: str, entries: str, location: str, group: str, writes: str = "") -> None:
    for item in entries.split():
        name, _, function = item.partition(":")
        FEATURES[name] = Feature(module, function or name, location, name in writes.split(), group)


_add("omnigraph_helper", "graph_inspect:inspect_graphs", "stage", "Live insight")
_add("omnigraph_helper", "graph_node_type:describe_node_type graph_recipes:list_recipes", "local", "Knowledge & docs")
_add("omnigraph_helper", "graph_plan:plan_recipe", "local", "Knowledge & docs")
_add("omnigraph_helper", "graph_apply:apply_recipe", "stage", "Scene: change safely", "graph_apply")
_add("graph_builder", "graph_node_search:node_search", "local", "Knowledge & docs")
_add("graph_builder", "graph_create:create_graph graph_add_node:add_node graph_connect:connect "
     "graph_disconnect:disconnect graph_set_value:set_value graph_add_variable:add_variable "
     "graph_delete_node:delete_node", "stage", "Scene: change safely",
     "graph_create graph_add_node graph_connect graph_disconnect graph_set_value graph_add_variable graph_delete_node")
_add("message_bus", "event_plan:plan_event event_names:event_name_variants", "local", "Knowledge & docs")
_add("message_bus", "event_send:send_event event_listen:start_listener event_stop:stop_listener event_status:listener_status",
     "kit", "Simulation & screenshots", "event_send event_listen event_stop")
_add("message_bus", "event_check_graph:check_graph_listener", "stage", "Live insight")
_add("variant_manager", "variant_list:list_variants variant_contents variant_compare:compare_variants variant_check:check_variants",
     "stage", "Layers")
_add("variant_manager", "variant_duplicate:duplicate_variant variant_rename:rename_variant variant_remove:remove_variant "
     "variant_create_set:create_variant_set variant_select:set_selection", "stage", "Layers",
     "variant_duplicate variant_rename variant_remove variant_create_set variant_select")
_add("import_helper", "asset_import_formats:supported_formats asset_import_plan:plan_import asset_detect_units:detect_units "
     "asset_wrap_units:wrap_units", "local", "Assets & physics", "asset_wrap_units")
_add("import_helper", "asset_import:import_asset asset_import_status:import_status", "kit", "Assets & physics", "asset_import")
_add("perf_advisor", "scene_performance:perf_report scene_payload_plan:convert_to_payload", "stage", "Live insight")
_add("perf_advisor", "scene_make_instanceable:make_instanceable", "stage", "Scene: change safely", "scene_make_instanceable")
_add("perf_advisor", "scene_frame_stats:live_frame_stats", "kit", "Live insight")
_add("animation", "animation_info:timeline_info animation_sample:sample animation_conveyor_plan:conveyor_plan", "stage", "Live insight")
_add("animation", "animation_timeline:set_timeline animation_keyframes:add_keyframes animation_turntable:turntable "
     "animation_move_along:move_along animation_swing:swing animation_clear:clear_animation", "stage", "Scene: change safely",
     "animation_timeline animation_keyframes animation_turntable animation_move_along animation_swing animation_clear")
_add("robot_import", "robot_urdf_summary:parse_urdf_summary robot_catalog:list_ready_robots robot_importer_info:importer_info "
     "robot_import_plan:plan_robot_import", "local", "Robots")
_add("robot_import", "robot_import:import_robot", "kit", "Robots", "robot_import")
_add("robot_import", "robot_add_ready:add_ready_robot", "stage", "Robots", "robot_add_ready")
_add("joint_control", "robot_joint_table:joint_table", "stage", "Robots")
_add("joint_control", "robot_drive_targets:set_drive_targets robot_drive_gains:set_drive_gains robot_apply_pose:apply_pose",
     "stage", "Robots", "robot_drive_targets robot_drive_gains robot_apply_pose")
_add("joint_control", "robot_save_pose:save_pose", "stage", "Robots", "robot_save_pose")
_add("joint_control", "robot_poses:list_poses robot_pose_targets:pose_targets", "local", "Robots")
_add("joint_control", "robot_joint_state:live_joint_state robot_live_move:live_move", "kit", "Robots", "robot_live_move")
_add("sensors", "sensor_catalog sensor_plan:plan_sensor", "local", "Robots")
_add("sensors", "sensor_list:list_sensors", "stage", "Robots")
_add("sensors", "sensor_add_camera:add_camera_sensor sensor_add_physics:add_physics_sensor", "stage", "Robots",
     "sensor_add_camera sensor_add_physics")
_add("sensors", "sensor_create:create_sensor_live sensor_read:read_sensor_live sensor_release:release_sensor_live", "kit", "Robots",
     "sensor_create sensor_release")
_add("pick_place", "robot_pick_place_lesson:lesson_plan robot_pick_place_script:generate_script", "local", "Robots")
_add("pick_place", "robot_pick_place_check:readiness_check", "stage", "Robots")
_add("ros2_check", "ros2_info ros2_environment:environment_check ros2_setup_plan:setup_plan", "local", "Robots")
_add("ros2_check", "ros2_graph_check:graph_check", "stage", "Robots")
_add("dataset", "dataset_check:check_dataset", "local", "Asset health")
_add("sdg", "sdg_plan:plan_sdg sdg_script", "local", "Simulation & screenshots")
_add("sdg", "sdg_start:start_sdg sdg_status sdg_cancel", "kit", "Simulation & screenshots", "sdg_start sdg_cancel")
_add("render_helper", "render_plan", "local", "Simulation & screenshots")
_add("render_helper", "render_capture", "kit", "Simulation & screenshots", "render_capture")
_add("render_helper", "render_sequence_plan:plan_image_sequence render_compare:compare_screenshots", "local", "Simulation & screenshots")
_add("render_helper", "render_turntable_plan:plan_turntable_render", "stage", "Simulation & screenshots")
_add("render_helper", "render_sequence render_job_status render_cancel", "kit", "Simulation & screenshots", "render_sequence render_cancel")
_add("blender_handoff", "blender_export_plan", "local", "Assets & physics")
_add("blender_handoff", "blender_handoff_check", "stage", "Asset health")
_add("extension_starter", "extension_create", "local", "Projects", "extension_create")
_add("extension_scaffold", "extension_scaffold", "local", "Projects", "extension_scaffold")
_add("extension_scaffold", "extension_try", "kit", "Projects", "extension_try")
_add("extension_scaffold", "window_text", "kit", "Live insight")
_add("extension_explain", "extension_explain:explain_extension", "local", "Projects")
_add("streaming_check", "streaming_ready_check", "local", "Projects")
_add("offline_pack", "offline_pack", "local", "Assets & physics", "offline_pack")
_add("demo_ready", "demo_ready_check", "local", "Assets & physics")
_add("missing_files", "missing_file_finder", "local", "Assets & physics", "missing_file_finder")
_add("rubric", "rubric_template", "local", "Learning Python & homework")
_add("rubric", "rubric_check:check_rubric", "stage", "Learning Python & homework")
_add("semantic_labels", "semantic_audit", "stage", "Live insight")
_add("semantic_labels", "semantic_labels:add_semantic_labels", "stage", "Scene: change safely", "semantic_labels")

_add("joints", "scene_create_joint:create_joint scene_add_drive:add_drive scene_set_joint_limits:set_joint_limits "
     "scene_add_articulation_root:add_articulation_root scene_create_gear_joint:create_gear_joint "
     "scene_create_rack_and_pinion_joint:create_rack_and_pinion_joint scene_set_joint_properties:set_joint_properties "
     "scene_set_distance_spring:set_distance_spring", "stage", "Robots",
     "scene_create_joint scene_add_drive scene_set_joint_limits scene_add_articulation_root scene_create_gear_joint "
     "scene_create_rack_and_pinion_joint scene_set_joint_properties scene_set_distance_spring")
_add("physics_extras", "scene_list_payloads:list_payloads", "stage", "Assets & physics")
_add("physics_extras", "scene_add_payload:add_payload scene_load_payloads:load_payloads "
     "scene_unload_payloads:unload_payloads scene_create_physics_material:create_physics_material "
     "scene_bind_physics_material:bind_physics_material scene_set_rigid_body_properties:set_rigid_body_properties",
     "stage", "Assets & physics",
     "scene_add_payload scene_load_payloads scene_unload_payloads scene_create_physics_material "
     "scene_bind_physics_material scene_set_rigid_body_properties")
_add("homework", "homework_check:check_homework", "stage", "Learning Python & homework")
_add("spawner", "scene_spawn_packages:spawn_packages", "stage", "Scene: change safely", "scene_spawn_packages")
_add("graph_builder", "graph_add_attribute:add_attribute graph_add_script_node:add_script_node", "stage",
     "Scene: change safely", "graph_add_attribute graph_add_script_node")
_add("joint_control", "robot_live_spin:live_spin", "kit", "Robots", "robot_live_spin")
_add("debug_trainer", "scene_diagnose:diagnose", "stage", "Live insight")
_add("debug_trainer", "debug_challenge_list:list_challenges debug_challenge_answer:check_answer", "local",
     "Learning Python & homework")
_add("debug_trainer", "debug_challenge_make:make_challenge", "local", "Learning Python & homework",
     "debug_challenge_make")
_add("script_check", "python_check_script:check_script", "local", "Learning Python & homework")
_add("composition_diagram", "scene_composition_diagram:diagram", "stage", "Live insight")
_add("schema_builder", "schema_plan:schema_plan schema_check:schema_check", "local", "Knowledge & docs")
_add("motion_recorder", "robot_record_start:record_start robot_record_stop:record_stop "
     "robot_replay_motion:replay_motion robot_replay_stop:replay_stop", "kit", "Robots",
     "robot_record_start robot_replay_motion")
_add("motion_recorder", "robot_compare_motion:compare_motion robot_recordings:list_recordings", "local", "Robots")
_add("colour_model", "sdg_train_colour_model:train_colour_model", "local", "Robots", "sdg_train_colour_model")
_add("live_pick", "robot_live_pick:live_pick", "kit", "Robots", "robot_live_pick")
_add("live_pick", "robot_live_pick_status:live_pick_status robot_live_pick_stop:live_pick_stop", "kit", "Robots")
_add("factory_cell", "scene_build_factory_cell:build_cell", "stage", "Scene: change safely", "scene_build_factory_cell")
_add("cloth", "physics_make_cloth:make_cloth", "stage", "Assets & physics", "physics_make_cloth")
_add("cloth", "physics_cloth_settle:settle_cloth", "kit", "Assets & physics", "physics_cloth_settle")
_add("data_link", "data_link_preview:preview_source", "local", "Live insight")
_add("data_link", "data_link_start:start_link", "kit", "Live insight", "data_link_start")
_add("data_link", "data_link_status:link_status data_link_stop:stop_link", "kit", "Live insight")
_add("usd_bughunt", "usd_bug_list:list_puzzles usd_bug_verify:verify_puzzle usd_bug_answer:check_answer", "local",
     "Learning Python & homework")
_add("usd_bughunt", "usd_bug_make:make_puzzle", "local", "Learning Python & homework", "usd_bug_make")
_add("live_challenge", "live_challenge_start:challenge_start live_challenge_check:challenge_check", "stage",
     "Learning Python & homework")
_add("exam.python_practice", "python_trial_run:trial_run", "local", "Learning Python & homework")
_add("homework", "homework_sessions", "local", "Learning Python & homework")
_add("code_verify", "usd_code_verify:verify_code", "local", "Knowledge & docs")
_add("usda_check", "usda_check:check_usda", "local", "Knowledge & docs")
_add("study_check", "study_check:check_study", "local", "Knowledge & docs")
_add("usda_explain", "usda_explain:explain_usda", "local", "Learning Python & homework")
_add("click_watch", "click_snapshot click_changes", "stage", "Live insight")
_add("click_python", "click_python", "stage", "Live insight")
_add("portfolio", "turntable_pose", "kit", "Simulation & screenshots")
_add("variant_speed", "variant_speed_test", "stage", "Live insight")
_add("pc_benchmark", "pc_benchmark_history", "local", "Health & connection")
_add("pc_benchmark", "frame_cap", "kit", "Health & connection", "frame_cap")
_add("code_freshness", "bridge_code_check:code_freshness", "kit", "Health & connection")
_add("code_freshness", "router_code_check:code_freshness", "local", "Health & connection")
_add("extension_check", "extension_check:check_extension", "local", "Knowledge & docs")
_add("mdl_info", "mdl_info", "local", "Knowledge & docs")
_add("asset_structure", "asset_scaffold", "local", "Assets & physics", "asset_scaffold")
_add("show_deliver", "scene_camera_frame scene_lighting_rig", "stage", "Lights/cameras/materials",
     "scene_camera_frame scene_lighting_rig")
_add("show_deliver", "asset_paths_report asset_validator_run", "local", "Knowledge & docs")
_add("show_deliver", "asset_paths_fix project_package project_git_files", "local", "Assets & physics",
     "asset_paths_fix project_package project_git_files")
_add("asset_structure", "mesh_check", "stage", "Live insight")
_add("asset_structure", "scene_set_pivot scene_scatter", "stage", "Scene: change safely", "scene_set_pivot scene_scatter")
_add("spec_builder", "look_presets", "local", "Knowledge & docs")
_add("usda_quiz", "usda_quiz:make_quiz usda_quiz_answer:answer_quiz", "local", "Learning Python & homework")
_add("spec_builder", "scene_build_from_spec:build_from_spec", "stage", "Scene: change safely",
     "scene_build_from_spec")
_add("spec_builder", "scene_check_spec:check_spec scene_spec_from_scene:spec_from_scene", "stage", "Live insight")
_add("asset_audit", "asset_library_inventory", "local", "Knowledge & docs")
# asset_inventory_export never changes the scene (it only writes a NEW csv file when dry_run=False), so it also runs on
# saved files (scene_file=...), like the course's Factory.usd.
_add("asset_audit", "kind_check material_audit instancing_report asset_inventory_export", "stage", "Live insight")
_add("asset_edit", "material_replace asset_repoint material_bind_pattern", "stage", "Scene: change safely",
     "material_replace asset_repoint material_bind_pattern")
_add("asset_audit", "texture_check units_check", "stage", "Live insight")
_add("save_check", "save_check risky_step_check save_preflight", "stage", "Live insight")
_add("instance_opportunities", "instance_opportunities", "stage", "Live insight")
_add("gpu_budget", "scene_gpu_budget", "stage", "Live insight")
_add("gpu_budget", "gpu_calibrate", "stage", "Health & connection")
_add("cad_names", "cad_name_decode", "stage", "Live insight")
_add("cad_names", "cad_display_names", "stage", "Scene: change safely", "cad_display_names")
_add("cad_names", "name_transcode", "local", "Knowledge & docs")
_add("exam_readiness", "exam_readiness", "local", "Exam prep")
_add("exam_lab", "exam_lab exam_lab_check", "local", "Exam prep", "exam_lab")
_add("scene_savepoint", "scene_savepoint scene_savepoint_list", "stage", "Live insight")
_add("scene_savepoint", "scene_savepoint_restore", "stage", "Scene: change safely", "scene_savepoint_restore")
_add("pc_migration", "pc_migration_check", "local", "Health & connection", "pc_migration_check")
_add("pc_path_fix", "pc_path_fix", "local", "Health & connection", "pc_path_fix")
_add("pc_first_run", "pc_first_run", "local", "Health & connection")
_add("robot_course", "robot_vs_source robot_joint_properties", "stage", "Robots", "robot_joint_properties")
_add("robot_course", "change_kind_report robot_test_stage", "local", "Robots", "robot_test_stage")
_add("simready", "simready_validate simready_package isaac_remote_check camera_math", "local", "Robots", "simready_package")
_add("simready", "sensor_mount_check", "stage", "Robots")
_add("isaac_course", "course_setup_check course_run course_run_status course_checkpoint", "local", "Learning", "course_run")
_add("instance_help", "instance_edit_help", "stage", "Live insight")
_add("vehicle_check", "vehicle_symmetry_check", "stage", "Live insight")
_add("body_axes", "body_axes_explain", "stage", "Live insight")
# Robot setup checks from the SO-100 arm livestream: gains + unit scale, articulation root, colliders + explode check.
_add("robot_setup_check", "robot_gains_check robot_articulation_root_check robot_collision_check", "stage", "Robots")
# The app's own clicks (menus, windows, actions, buttons), opening a scene and switching extensions: Kit only.
_add("kit_ui", "ui_targets ui_click scene_open scene_open_status extension_find extension_toggle", "kit",
     "Live insight", "ui_click scene_open extension_toggle")
_add("kit_ui", "viewport_view_info", "kit", "Simulation & screenshots")
_add("kit_ui", "viewport_visible_prims", "stage", "Simulation & screenshots")
# Started by the router's bridge_reload (never a caller-supplied script: only the two reload scripts are allowed).
_add("bridge_reload", "bridge_reload_self", "kit", "Live insight")
# SDG coach: the route with "you are here", Actor SDG YAML check (NVIDIA's own schema), NVIDIA's dataset checklist.
_add("sdg_coach", "sdg_map sdg_dataset_quality", "local", "Simulation & screenshots")
_add("sdg_coach", "sdg_actor_config_check", "local", "Simulation & screenshots", "sdg_actor_config_check")
_add("sdg_coach", "sdg_where_am_i", "stage", "Simulation & screenshots")
_add("sdg_expert", "sdg_design", "local", "Simulation & screenshots")
_add("material_dedupe", "material_dedupe", "stage", "Lights/cameras/materials", "material_dedupe")
_add("camera_walk", "camera_walk", "stage", "Lights/cameras/materials", "camera_walk")
_add("interview_quiz", "interview_quiz interview_answer interview_answer_check", "local", "Exam prep")
_add("unity_catalog", "unity_configurator_read", "local", "Projects")
_add("physics_drift", "physics_drift_test", "kit", "Assets & physics", "physics_drift_test")
_add("physics_drift", "session_try_apply session_try_restore", "kit", "Assets & physics")
_add("scene_cleanup", "unused_cleanup", "stage", "Scene: change safely", "unused_cleanup")
_add("variant_tour", "variant_tour_summary", "stage", "Live insight")
_add("variant_tour", "variant_preview_select variant_preview_restore", "kit", "Live insight")
_add("file_diff", "file_diff_explain", "local", "Live insight")
_add("asset_map", "asset_map", "local", "Assets & physics", "asset_map")
_add("variant_proxy", "variant_fill_proxy", "stage", "Scene: change safely", "variant_fill_proxy")
_add("configurator", "configurator_build", "stage", "Scene: change safely", "configurator_build")
_add("joint_response", "joint_step_measure", "kit", "Robots", "joint_step_measure")
_add("props_course", "prop_check collider_fit_check scale_trap_check scene_contract_check", "stage", "Robots")
_add("props_course", "inertia_for path_usage_find isaac_launch", "local", "Robots")
_add("sdg_course", "course_models_status course_dataset_check", "local", "Simulation & screenshots")
_add("sil_course", "sil_results policy_inspect", "local", "Robots")
_add("composer_review", "scene_compare", "local", "Live insight")
_add("composer_review", "light_check", "stage", "Live insight")
_add("instancing_lab", "instance_refine_preview point_instancer_check", "stage", "Live insight")
_add("guide_cards", "guide_cards", "local", "Knowledge & docs")
_add("measure_tools", "scene_measure scene_clash_check scene_floor_plan", "stage", "Live insight")
_add("composer_reports", "composer_file_info camera_report transform_audit", "stage", "Live insight")
_add("scene_query", "scene_query collection_report", "stage", "Live insight")
_add("layer_insight", "layer_dead_opinions material_where_used", "stage", "Live insight")
_add("prim_tools", "prim_compare scene_outline", "stage", "Live insight")
_add("rename_impact", "rename_impact", "stage", "Live insight")
_add("layer_organize", "layer_organize_plan", "stage", "Live insight")
_add("report_card", "scene_report_card", "stage", "Live insight")
_add("course_docs", "course_doc_search course_page_windows", "local", "Knowledge & docs")
_add("course_study", "course_lesson_brief course_glossary course_progress course_cards course_words", "local", "Knowledge & docs")
_add("course_project", "course_milestone_diff course_where_am_i course_project_status", "local", "Robots")
_add("props_course", "prop_drop_place prop_drop_measure prop_drop_cleanup", "kit", "Robots",
     "prop_drop_place prop_drop_measure prop_drop_cleanup")
_add("robot_live_tests", "snap_limits_run pose_errors_run", "kit", "Robots", "snap_limits_run pose_errors_run")
_add("asset_edit", "asset_collect material_library_create", "local", "Assets & physics",
     "asset_collect material_library_create")
_add("kit_members", "kit_object_members:object_members", "kit", "Knowledge & docs")
_add("study_memory", "snippet_save:save_snippet snippet_find:find_snippets lesson_add:add_lesson "
     "lesson_find:find_lessons", "local", "Knowledge & docs", "snippet_save lesson_add")
_add("study_memory", "card_add:add_card card_due:due_cards card_answer:answer_card", "local",
     "Learning Python & homework", "card_add")
_add("study_memory", "cards_from_mistakes", "local", "Learning Python & homework", "cards_from_mistakes")
_add("value_story","scene_why_value:why_value scene_what_if:what_if", "stage", "Live insight")
_add("session_lessons", "class_transcripts:find_transcripts class_session_plan:session_plan class_lesson:lesson "
     "class_check_claims:check_claims", "local", "Learning Python & homework")

# search_dirs stays internal so MCP callers cannot point a reader at arbitrary folders.
_INTERNAL = {"stage", "undo_stack", "deadline", "runner", "which", "env", "wait", "search_dirs", "kit_members"}


# Tools whose findings can carry NVIDIA doc sources (router-side, after the live or saved-file call).
DOC_SOURCE_TOOLS = frozenset({"scene_diagnose"})


def function(name: str) -> Any:
    spec = FEATURES[name]
    return getattr(importlib.import_module("." + spec.module, __package__), spec.function)


def signature(name: str) -> inspect.Signature:
    """JSON-friendly public signature; no injected callbacks, stage objects or code execution."""
    fn = function(name)
    parameters = []
    for param in inspect.signature(fn).parameters.values():
        if param.name in _INTERNAL or param.kind == param.VAR_POSITIONAL:
            continue
        if param.kind == param.VAR_KEYWORD:
            parameters.append(inspect.Parameter("options", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=dict[str, Any] | None))
            continue
        # Preserve real validation in the function. In particular bool coercion by
        # Pydantic must not turn a malformed "false" into permission to write.
        default = True if param.name == "dry_run" else param.default
        parameters.append(param.replace(kind=inspect.Parameter.KEYWORD_ONLY, annotation=Any, default=default))
    if FEATURES[name].mutates and not any(p.name == "dry_run" for p in parameters):
        parameters.append(inspect.Parameter("dry_run", inspect.Parameter.KEYWORD_ONLY, default=True, annotation=Any))
    return inspect.Signature(parameters, return_annotation=dict)


def invoke(name: str, arguments: dict[str, Any], *, stage: Any = None, allow_kit: bool = False,
           undo_stack: Any = None, inject: dict[str, Any] | None = None) -> dict:
    """Call only an allowlisted function. Only literal False can authorize a write."""
    if name not in FEATURES:
        return {"ok": False, "error": f"Unknown feature: {name}"}
    spec = FEATURES[name]
    try:
        json.dumps(arguments, allow_nan=False)
        bound = signature(name).bind(**arguments)
        bound.apply_defaults()
        values = dict(bound.arguments)
        dry = values.pop("dry_run", True) is not False
        options = values.pop("options", None) or {}
        if not isinstance(options, dict) or any(k in _INTERNAL or k in values or k == "dry_run" for k in options):
            raise ValueError("options cannot override reserved or named parameters")
        fn = function(name)
        raw = inspect.signature(fn).parameters
        if spec.mutates and "dry_run" not in raw and dry:
            return {"ok": True, "dry_run": True, "written": False, "tool": name, "plan": values}
        values.update(options)
        if "dry_run" in raw:
            values["dry_run"] = dry
        if spec.location == "kit" and not allow_kit:
            return {"ok": False, "unsupported": True, "needs_bridge_update": True,
                    "message": "This operation requires the updated live Kit bridge.", "written": False}
        if spec.location == "stage":
            if stage is None:
                return {"ok": False, "error": "A USD stage is required", "written": False}
            values["stage"] = stage
        if "undo_stack" in raw and not dry:
            values["undo_stack"] = undo_stack
        for key, value in (inject or {}).items():  # router-side callbacks only, never from the caller's arguments
            if key in _INTERNAL and key in raw:
                values[key] = value
        result = fn(**values)
        return result if isinstance(result, dict) else {"ok": True, "result": result}
    except (ValueError, TypeError, KeyError, ImportError, OSError, RuntimeError) as exc:
        return {"ok": False, "error": str(exc), "written": False, "tool": name}


def rpc_call(bridge: Any, params: dict) -> dict:
    """Kit main-thread handler. Router-local operations cannot be invoked through RPC."""
    name = params.get("tool")
    arguments = params.get("arguments", {})
    if not isinstance(name, str) or name not in FEATURES or FEATURES[name].location == "local" or not isinstance(arguments, dict):
        return {"ok": False, "error": "Unknown live feature or malformed arguments", "written": False}
    stage = bridge._require_stage() if FEATURES[name].location == "stage" else None
    return invoke(name, arguments, stage=stage, allow_kit=True,
                  undo_stack=getattr(bridge, "_undo_stack", None))


def register(app: Any, router: Any, file_mode: Any) -> dict[str, Any]:
    """Register typed tools while sharing the allowlist and validation with RPC."""
    tools = {}
    def make_call(name, spec):
        def call(**arguments):
            docs = arguments.pop("docs", False) if name in DOC_SOURCE_TOOLS else False
            result = run(**arguments)
            if docs is True and isinstance(result, dict):
                from .doc_sources import attach
                result = attach(result)
            return result

        def kit_members(expression: str, member_names: list[str]) -> Any:
            """usd_code_verify's live check: ask the open app's bridge (Composer or Isaac) about a Kit object."""
            rpc = getattr(getattr(getattr(router, "_scene", None), "_bridge", None), "_rpc", None)
            if not callable(rpc):
                return None
            return rpc("feature_call", {"tool": "kit_object_members",
                                        "arguments": {"expression": expression, "names": member_names}})

        def run(**arguments):
            if spec.location == "local":
                # A local tool's own scene_file parameter (usd_code_verify: the scene to run on) stays an argument;
                # saved-file mode below is only for stage tools.
                inject = {"kit_members": kit_members} if name == "usd_code_verify" else None
                return invoke(name, arguments, inject=inject)
            scene_file = arguments.pop("scene_file", None)
            if scene_file is not None:
                if spec.mutates or spec.location != "stage":
                    return {"ok": False, "error": "Saved-file mode is read-only", "written": False}
                return file_mode(router, scene_file, lambda stage: invoke(name, arguments, stage=stage))
            bridge = router._scene._bridge
            rpc = getattr(bridge, "_rpc", None)
            if callable(rpc):
                try:
                    return rpc("feature_call", {"tool": name, "arguments": arguments})
                except ValueError as exc:
                    return {"ok": False, "error": str(exc), "needs_bridge_update": True, "written": False}
                except TimeoutError:
                    # Seen live 2026-12-19: gpu_calibrate on the 30,702-prim Factory timed out twice in Composer;
                    # the same call with scene_file=<the open file> ran in the router (no 15 s limit) and worked.
                    if spec.mutates or spec.location != "stage":
                        raise
                    return {"ok": False, "timed_out": True, "written": False,
                            "error": f"{name} took longer than the live bridge waits (big scene). Call it again with "
                                     "scene_file=<the open scene's saved file>: it then runs in the router on the "
                                     "saved file, with no time limit (unsaved edits are not included)."}
            return {"ok": False, "unsupported": True, "needs_bridge_update": True,
                    "message": "This operation needs the updated live bridge or an explicit scene_file for reading.", "written": False}

        return call

    for name, spec in FEATURES.items():
        call = make_call(name, spec)

        parameters = list(signature(name).parameters.values())
        if spec.location == "stage" and not spec.mutates:
            parameters.append(inspect.Parameter("scene_file", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None))
        doc = (inspect.getdoc(function(name)) or name).split("\n\n")[0]
        if name in DOC_SOURCE_TOOLS:
            parameters.append(inspect.Parameter("docs", inspect.Parameter.KEYWORD_ONLY, default=False, annotation=bool))
            doc += ("\ndocs=True adds NVIDIA doc sources (title, link, short quote) to each finding, from the local "
                    "USD Code doc MCP (port 9903); slower, needs that server running.")
        call.__name__ = name
        call.__doc__ = doc + "\nOnly dry_run=False permits an edit; no automatic saving."
        call.__signature__ = inspect.Signature(parameters, return_annotation=dict)
        call.__annotations__ = {p.name: p.annotation for p in parameters} | {"return": dict}
        app.tool(name=name)(call)
        tools[name] = call
    return tools
