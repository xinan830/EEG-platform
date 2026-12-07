"""Anatomical metadata catalog for the 104 Allen cortical gyri and deep structures."""

from __future__ import annotations

# 52 paired cortical structures ordered by lobe (1=额叶, 2=顶叶, 3=颞叶, 4=枕叶, 5=边缘叶, 6=脑岛)
CORTEX_STRUCTURES: list[dict[str, object]] = [
    # Frontal (17)
    {"base": "Allen_superior_frontal_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "额上回", "name_en": "Superior Frontal Gyrus", "func": "工作记忆、高级执行控制与自我意识", "elec_lh": "F3", "elec_rh": "F4", "color": "#F87171"},
    {"base": "Allen_middle_frontal_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "额中回", "name_en": "Middle Frontal Gyrus", "func": "背外侧前额叶 · 认知控制与注意力调控", "elec_lh": "F3", "elec_rh": "F4", "color": "#EF4444"},
    {"base": "Allen_inferior_frontal_gyrus_opercular_part", "lobe_id": 1, "lobe": "额叶", "name_zh": "额下回盖部 (Broca)", "name_en": "IFG Pars Opercularis", "func": "语言产出、音韵加工与动作抑制", "elec_lh": "F7", "elec_rh": "F8", "color": "#FB7185"},
    {"base": "Allen_inferior_frontal_gyrus_triangular_part", "lobe_id": 1, "lobe": "额叶", "name_zh": "额下回三角部 (Broca)", "name_en": "IFG Pars Triangularis", "func": "语义检索与句法组织（左侧语言区）", "elec_lh": "F7", "elec_rh": "F8", "color": "#F43F5E"},
    {"base": "Allen_precentral_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "中央前回", "name_en": "Precentral Gyrus (M1)", "func": "初级运动皮层 · 控制对侧躯体精细运动", "elec_lh": "C3", "elec_rh": "C4", "color": "#EA580C"},
    {"base": "Allen_paracentral_lobule_rostral_part", "lobe_id": 1, "lobe": "额叶", "name_zh": "中央旁小叶前部", "name_en": "Paracentral Lobule (Rostral)", "func": "下肢运动控制与辅助运动区功能", "elec_lh": "Cz", "elec_rh": "Cz", "color": "#F97316"},
    {"base": "Allen_frontal_pole", "lobe_id": 1, "lobe": "额叶", "name_zh": "额极", "name_en": "Frontal Pole (BA10)", "func": "多任务前瞻规划与元认知决策", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#FB923C"},
    {"base": "Allen_frontal_operculum", "lobe_id": 1, "lobe": "额叶", "name_zh": "额盖", "name_en": "Frontal Operculum", "func": "言语韵律、味觉整合与认知切换", "elec_lh": "F7", "elec_rh": "F8", "color": "#FCA5A5"},
    {"base": "Allen_frontomarginal_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "额缘回", "name_en": "Frontomarginal Gyrus", "func": "前额叶情绪评估与目标维持", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#FDA4AF"},
    {"base": "Allen_gyrus_rectus_straight_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "直回", "name_en": "Gyrus Rectus", "func": "眶额内侧 · 奖赏价值评估与情绪调节", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#DC2626"},
    {"base": "Allen_medial_orbital_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "内侧眶回", "name_en": "Medial Orbital Gyrus", "func": "主观价值表征与社会决策", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#E11D48"},
    {"base": "Allen_lateral_orbital_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "外侧眶回", "name_en": "Lateral Orbital Gyrus", "func": "冲动抑制与负性反馈学习", "elec_lh": "F7", "elec_rh": "F8", "color": "#BE123C"},
    {"base": "Allen_anterior_intermediate_orbital_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "前中间眶回", "name_en": "Anterior Orbital Gyrus", "func": "多模态奖赏预期与嗅觉整合", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#F59E0B"},
    {"base": "Allen_posterior_intermediate_orbital_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "后中间眶回", "name_en": "Posterior Orbital Gyrus", "func": "内脏情绪唤醒与自主神经调控", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#D97706"},
    {"base": "Allen_rostral_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "吻回", "name_en": "Rostral Gyrus", "func": "内侧前额叶 · 情绪冲突监控", "elec_lh": "Fz", "elec_rh": "Fz", "color": "#B91C1C"},
    {"base": "Allen_lateral_olfactory_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "外侧嗅回", "name_en": "Lateral Olfactory Gyrus", "func": "初级嗅觉传导与气味辨别", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#9F1239"},
    {"base": "Allen_subcallosal_gyrus_parolfactory_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "胼胝体下回", "name_en": "Subcallosal Gyrus", "func": "情绪心境调节与内脏反应枢纽", "elec_lh": "Fz", "elec_rh": "Fz", "color": "#F472B6"},
    # Parietal (7)
    {"base": "Allen_postcentral_gyrus", "lobe_id": 2, "lobe": "顶叶", "name_zh": "中央后回", "name_en": "Postcentral Gyrus (S1)", "func": "初级体感皮层 · 处理触压觉与本体感觉", "elec_lh": "C3", "elec_rh": "C4", "color": "#3B82F6"},
    {"base": "Allen_paracentral_lobule_caudal_part", "lobe_id": 2, "lobe": "顶叶", "name_zh": "中央旁小叶后部", "name_en": "Paracentral Lobule (Caudal)", "func": "下肢体感接收与内脏感觉整合", "elec_lh": "Cz", "elec_rh": "Cz", "color": "#2563EB"},
    {"base": "Allen_supraparietal_lobule", "lobe_id": 2, "lobe": "顶叶", "name_zh": "顶上小叶", "name_en": "Superior Parietal Lobule", "func": "空间视觉注意与手眼运动协调", "elec_lh": "P3", "elec_rh": "P4", "color": "#60A5FA"},
    {"base": "Allen_supramarginal_gyrus", "lobe_id": 2, "lobe": "顶叶", "name_zh": "缘上回", "name_en": "Supramarginal Gyrus", "func": "语音工作记忆、共情与体感整合", "elec_lh": "P3", "elec_rh": "P4", "color": "#0EA5E9"},
    {"base": "Allen_angular_gyrus", "lobe_id": 2, "lobe": "顶叶", "name_zh": "角回", "name_en": "Angular Gyrus", "func": "语义整合、数字计算与情景记忆提取", "elec_lh": "P3", "elec_rh": "P4", "color": "#38BDF8"},
    {"base": "Allen_precuneus", "lobe_id": 2, "lobe": "顶叶", "name_zh": "楔前叶", "name_en": "Precuneus", "func": "默认网络核心 · 视空间意象与自我反思", "elec_lh": "Pz", "elec_rh": "Pz", "color": "#0284C7"},
    {"base": "Allen_parietal_operculum", "lobe_id": 2, "lobe": "顶叶", "name_zh": "顶盖 (S2)", "name_en": "Parietal Operculum", "func": "次级体感皮层 · 痛觉与触觉识别", "elec_lh": "C3", "elec_rh": "C4", "color": "#1D4ED8"},
    # Temporal (11)
    {"base": "Allen_superior_temporal_gyrus", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞上回", "name_en": "Superior Temporal Gyrus", "func": "听觉语音理解与社会线索感知", "elec_lh": "T7", "elec_rh": "T8", "color": "#22C55E"},
    {"base": "Allen_middle_temporal_gyrus", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞中回", "name_en": "Middle Temporal Gyrus", "func": "词汇语义提取与视听跨模态整合", "elec_lh": "T7", "elec_rh": "T8", "color": "#16A34A"},
    {"base": "Allen_inferior_temporal_gyrus", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞下回", "name_en": "Inferior Temporal Gyrus", "func": "高级视觉物体与面孔特征识别", "elec_lh": "P7", "elec_rh": "P8", "color": "#15803D"},
    {"base": "Allen_temporal_pole", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞极", "name_en": "Temporal Pole", "func": "社会语义记忆与情绪关联枢纽", "elec_lh": "F7", "elec_rh": "F8", "color": "#4ADE80"},
    {"base": "Allen_transverse_temporal_gyrus_Heschls_gyrus", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞横回 (Heschl)", "name_en": "Heschl's Gyrus (A1)", "func": "初级听觉皮层 · 音调与节律解码", "elec_lh": "T7", "elec_rh": "T8", "color": "#10B981"},
    {"base": "Allen_planum_polare", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞极平面", "name_en": "Planum Polare", "func": "音乐旋律与语音声学特征分析", "elec_lh": "T7", "elec_rh": "T8", "color": "#059669"},
    {"base": "Allen_planum_temporale", "lobe_id": 3, "lobe": "颞叶", "name_zh": "颞平面 (Wernicke)", "name_en": "Planum Temporale", "func": "语言感觉理解与空间听觉定位", "elec_lh": "P7", "elec_rh": "P8", "color": "#34D399"},
    {"base": "Allen_occipitotemporal_fusiform_gyrus_temporal_part", "lobe_id": 3, "lobe": "颞叶", "name_zh": "梭状回颞部", "name_en": "Fusiform Gyrus (Temporal)", "func": "面孔识别 (FFA) 与文字视觉词形区", "elec_lh": "P7", "elec_rh": "P8", "color": "#6EE7B7"},
    {"base": "Allen_perirhinal_gyrus_rostral_part_of_FuGt", "lobe_id": 3, "lobe": "颞叶", "name_zh": "鼻周回", "name_en": "Perirhinal Cortex", "func": "物体熟悉感判断与陈述性记忆编码", "elec_lh": "T7", "elec_rh": "T8", "color": "#84CC16"},
    {"base": "Allen_piriform_region", "lobe_id": 3, "lobe": "颞叶", "name_zh": "梨状皮层", "name_en": "Piriform Cortex", "func": "初级嗅觉皮层 · 气味模式识别", "elec_lh": "F7", "elec_rh": "F8", "color": "#65A30D"},
    {"base": "Allen_gyrus_ambiens", "lobe_id": 3, "lobe": "颞叶", "name_zh": "环回", "name_en": "Gyrus Ambiens", "func": "杏仁周皮层 · 嗅觉与边缘情绪连接", "elec_lh": "T7", "elec_rh": "T8", "color": "#047857"},
    # Occipital (6)
    {"base": "Allen_superior_occipital_gyrus", "lobe_id": 4, "lobe": "枕叶", "name_zh": "枕上回", "name_en": "Superior Occipital Gyrus", "func": "背侧视觉通路 · 空间运动与视野注意", "elec_lh": "O1", "elec_rh": "O2", "color": "#FBBF24"},
    {"base": "Allen_inferior_occipital_gyrus", "lobe_id": 4, "lobe": "枕叶", "name_zh": "枕下回", "name_en": "Inferior Occipital Gyrus", "func": "早期面孔与物体轮廓特征提取", "elec_lh": "O1", "elec_rh": "O2", "color": "#F59E0B"},
    {"base": "Allen_occipital_pole", "lobe_id": 4, "lobe": "枕叶", "name_zh": "枕极 (V1)", "name_en": "Occipital Pole", "func": "中央凹初级视觉皮层 · 高敏 Alpha 节律源", "elec_lh": "O1", "elec_rh": "O2", "color": "#EAB308"},
    {"base": "Allen_cuneus", "lobe_id": 4, "lobe": "枕叶", "name_zh": "楔叶", "name_en": "Cuneus", "func": "基础视觉空间加工与视觉注意调制", "elec_lh": "O1", "elec_rh": "O2", "color": "#CA8A04"},
    {"base": "Allen_lingual_gyrus_medial_occipitotemporal_gyrus", "lobe_id": 4, "lobe": "枕叶", "name_zh": "舌回", "name_en": "Lingual Gyrus", "func": "视觉记忆编码、梦境意象与文字加工", "elec_lh": "O1", "elec_rh": "O2", "color": "#FCD34D"},
    {"base": "Allen_lateral_occipitotemporal_fusiform_gyrus_occipital_part", "lobe_id": 4, "lobe": "枕叶", "name_zh": "梭状回枕部", "name_en": "Fusiform Gyrus (Occipital)", "func": "颜色知觉与高级视觉表征转换", "elec_lh": "O1", "elec_rh": "O2", "color": "#D97706"},
    # Limbic (6)
    {"base": "Allen_cingulate_gyrus_rostral_anterior_part", "lobe_id": 5, "lobe": "边缘叶", "name_zh": "前扣带回", "name_en": "Anterior Cingulate Gyrus", "func": "认知冲突监控、痛觉情绪与 Theta 节律源", "elec_lh": "Fz", "elec_rh": "Fz", "color": "#A855F7"},
    {"base": "Allen_cingulate_gyrus_caudal_posterior_part", "lobe_id": 5, "lobe": "边缘叶", "name_zh": "后扣带回", "name_en": "Posterior Cingulate Gyrus", "func": "默认网络核心 · 自传体记忆与内省意识", "elec_lh": "Pz", "elec_rh": "Pz", "color": "#9333EA"},
    {"base": "Allen_paracingulate_gyrus", "lobe_id": 1, "lobe": "额叶", "name_zh": "旁扣带回", "name_en": "Paracingulate Gyrus", "func": "心智化推演、社会认知与执行准备", "elec_lh": "Fp1", "elec_rh": "Fp2", "color": "#FB7185"},
    {"base": "Allen_ingulo_parahippocampal_isthmus", "lobe_id": 5, "lobe": "边缘叶", "name_zh": "扣带回峡部", "name_en": "Isthmus Cingulate", "func": "连接后扣带与海马旁回的记忆桥接区", "elec_lh": "Pz", "elec_rh": "Pz", "color": "#7E22CE"},
    {"base": "Allen_anterior_parahippocampal_gyrus", "lobe_id": 5, "lobe": "边缘叶", "name_zh": "海马旁回前部", "name_en": "Parahippocampal Gyrus (Ant)", "func": "内嗅皮层 · 海马情景记忆主要输入通道", "elec_lh": "T7", "elec_rh": "T8", "color": "#8B5CF6"},
    {"base": "Allen_posterior_parahippocampal_gyrus", "lobe_id": 5, "lobe": "边缘叶", "name_zh": "海马旁回后部", "name_en": "Parahippocampal Gyrus (Post)", "func": "场景识别 (PPA) 与空间导航记忆", "elec_lh": "P7", "elec_rh": "P8", "color": "#6D28D9"},
    # Insula (5)
    {"base": "Allen_long_insular_gyri", "lobe_id": 6, "lobe": "脑岛", "name_zh": "长岛回", "name_en": "Long Insular Gyri", "func": "后岛叶 · 内脏感觉、痛温觉与躯体稳态", "elec_lh": "T7", "elec_rh": "T8", "color": "#14B8A6"},
    {"base": "Allen_short_insular_gyri", "lobe_id": 6, "lobe": "脑岛", "name_zh": "短岛回", "name_en": "Short Insular Gyri", "func": "前岛叶 · 突显网络核心、共情与主观感受", "elec_lh": "F7", "elec_rh": "F8", "color": "#0D9488"},
    {"base": "Allen_limen_insula", "lobe_id": 6, "lobe": "脑岛", "name_zh": "岛阈", "name_en": "Limen Insulae", "func": "岛叶与颞/额叶交界 · 嗅味觉与自主神经整合", "elec_lh": "F7", "elec_rh": "F8", "color": "#2DD4BF"},
    {"base": "Allen_frontal_agranular_insular_cortex_area_Fl", "lobe_id": 6, "lobe": "脑岛", "name_zh": "额无颗粒岛叶皮层", "name_en": "Frontal Agranular Insula", "func": "情绪唤醒与自主神经调控枢纽", "elec_lh": "F7", "elec_rh": "F8", "color": "#06B6D4"},
    {"base": "Allen_temporal_agranular_insular_cortex_area_Tl", "lobe_id": 6, "lobe": "脑岛", "name_zh": "颞无颗粒岛叶皮层", "name_en": "Temporal Agranular Insula", "func": "边缘系统与听觉/内感受整合", "elec_lh": "T7", "elec_rh": "T8", "color": "#0891B2"},
]

CORTEX_LOBE_MAP: dict[str, int] = {str(item["base"]): int(item["lobe_id"]) for item in CORTEX_STRUCTURES}

_SKIP_DEEP_KW = ("white_matter", "cerebellar_deep_nuclei")
_VENTRICLE_CC_KW = (
    "corpus_callosum",
    "ventricle",
    "aqueduct",
    "anterior_commissure",
    "optic_chiasm",
    "optic_tract",
    "optic_radiation",
    "central_canal",
)
_LIMBIC_DEEP_KW = (
    "hippocampus",
    "amygdal",
    "fornix",
    "mammill",
    "stria_terminalis",
    "septal",
    "basal_forebrain",
    "habenul",
    "olfactory_bulb",
    "olfactory_tract",
    "anterior_olfactory",
)

DEEP_STRUCTURE_SPECS: dict[str, tuple[str, str, str]] = {
    # Limbic (16 bases)
    "Allen_olfactory_bulb": ("嗅球", "#F9A8D4", "初级嗅觉第一级中继站，接收鼻腔嗅神经纤维并编码气味特征"),
    "Allen_olfactory_tract": ("嗅束", "#F472B6", "由嗅球向后投射至梨状皮层与杏仁核的主要嗅觉白质纤维束"),
    "Allen_anterior_olfactory_nucleus": ("前嗅核", "#FBCFE8", "位于嗅束后端，负责双侧嗅觉信息交互整合与调制"),
    "Allen_basal_forebrain": ("基底前脑", "#E879F9", "胆碱能神经元富集区（含 Meynert 基底核），调控全脑觉醒与注意"),
    "Allen_septal_nuclei": ("隔核", "#C084FC", "调控海马 Theta 节律起搏、奖赏情绪与自主神经反应"),
    "Allen_amygdaloid_complex": ("杏仁核复合体", "#F43F5E", "颞叶前内侧情绪中枢主体，负责情绪效价评估、恐惧学习与警觉"),
    "Allen_anterior_amygdaloid_area": ("前杏仁区", "#FB7185", "杏仁核前端移行区，参与嗅觉-情绪整合与杏仁核输入调制"),
    "Allen_amygdalohippocampal_area": ("杏仁海马移行区", "#E11D48", "连接杏仁核与海马头的移行结构，协调情绪记忆编码"),
    "Allen_bed_nucleus_of_stria_terminalis": ("终纹床核 (BNST)", "#A855F7", "扩展杏仁核核心，调控持续性焦虑、威胁预期与应激反应"),
    "Allen_habenular_nuclei": ("缰核", "#9333EA", "上丘脑核团，参与负性奖赏预测误差编码与情绪动机抑制"),
    "Allen_fornix": ("穹窿", "#D946EF", "C 形拱状白质纤维束，将海马输出投射至乳头体与隔区"),
    "Allen_mammillothalamic_tract": ("乳头丘脑束", "#C026D3", "连接乳头体与丘脑前核的 Papez 记忆环路关键纤维束"),
    "Allen_mammillary_region_of_HTH": ("下丘脑乳头体区", "#A21CAF", "Papez 记忆环路重要中继站，参与空间记忆与情景记忆巩固"),
    "Allen_head_of_hippocampus": ("海马头", "#EC4899", "海马最前端膨大部，紧邻杏仁核，侧重情绪相关记忆与应激调节"),
    "Allen_body_of_hippocampus": ("海马体部", "#DB2777", "海马中段主体，核心负责陈述性情景记忆编码与空间地图构建"),
    "Allen_tail_of_hippocampus": ("海马尾部", "#BE185D", "海马后端弯曲部，侧重精细空间导航与视觉情景记忆提取"),
    # Thalamus & Basal Ganglia (42 bases)
    "Allen_head_of_caudate": ("尾状核头", "#F59E0B", "背侧纹状体前部，连接前额叶，参与认知灵活度与目标导向决策"),
    "Allen_body_of_caudate": ("尾状核体", "#D97706", "背侧纹状体中段，协同顶额皮层处理空间工作记忆与眼动控制"),
    "Allen_tail_of_caudate": ("尾状核尾", "#B45309", "沿侧脑室下角弯曲延伸至颞叶，参与视觉类别学习与习惯记忆"),
    "Allen_putamen": ("壳核", "#EA580C", "纹状体外侧部，核心调控运动程序准备、技能学习与动作执行"),
    "Allen_posteroventral_putamen": ("后腹侧壳核", "#C2410C", "壳核后腹侧亚区，与感觉运动皮层紧密投射，参与精细动作节律"),
    "Allen_nucleus_accumbens": ("伏隔核", "#FBBF24", "腹侧纹状体奖赏核心，整合多巴胺动机、强化学习与愉悦体验"),
    "Allen_external_segment_of_globus_pallidus": ("外侧苍白球 (GPe)", "#CA8A04", "基底节间接通路核心中继核，平衡运动抑制与兴奋门控"),
    "Allen_internal_segment_of_globus_pallidus": ("内侧苍白球 (GPi)", "#A16207", "基底节主要输出核，经丘脑调控大脑皮层运动指令释放"),
    "Allen_claustrum": ("屏状核", "#FCD34D", "岛叶深面薄片状灰质，参与跨模态感觉整合与注意同步"),
    "Allen_subthalamic_nucleus": ("丘脑底核 (STN)", "#9A3412", "基底节超直接通路关键核团，负责快速动作制动与冲突抑制"),
    "Allen_central_nuclear_group": ("杏仁核中央核", "#9F1239", "杏仁核主要输出核，驱动恐惧与压力下的自主神经及行为反应"),
    "Allen_lateral_nucleus": ("杏仁核外侧核", "#E11D48", "杏仁核感觉输入主门户，接收听觉/视觉/体感线索建立恐惧联结"),
    "Allen_basolateral_nucleus_basal_nucleus": ("杏仁核基底外侧核", "#FB7185", "杏仁核最大亚核，与前额叶及海马双向连接参与情绪记忆巩固"),
    "Allen_basomedial_nucleus_accessory_basal_nucleus": ("杏仁核基底内侧核", "#FDA4AF", "杏仁核副基底核，协调情绪唤醒、摄食与内分泌自主调节"),
    "Allen_anterior_cortical_nucleus": ("杏仁核前皮质核", "#F472B6", "杏仁核前表面皮质亚核，直接接收嗅球输入并触发嗅觉情绪反应"),
    "Allen_posterior_cortical_nucleus": ("杏仁核后皮质核", "#EC4899", "杏仁核后表面皮质亚核，参与社会气味信息与本能情绪整合"),
    "Allen_medial_nucleus": ("杏仁核内侧核", "#BE123C", "杏仁核内侧亚核，调控防御反应、社会线索识别与下丘脑内分泌"),
    "Allen_thalamus": ("丘脑主体", "#60A5FA", "间脑最大灰质团块，全脑感觉运动上行中继与皮层节律起搏枢纽"),
    "Allen_anterior_nuclear_complex_of_thalamus": ("丘脑前核群", "#3B82F6", "接收乳头丘脑束并投射至扣带回，Papez 情景记忆环路核心站"),
    "Allen_lateral_dorsal_nucleus_of_thalamus": ("丘脑外侧背核 (LD)", "#2563EB", "投射至后扣带回与海马旁回，参与空间定向与情景记忆"),
    "Allen_mediodorsal_nucleus_of_thalamus": ("丘脑背内侧核 (MD)", "#1D4ED8", "与前额叶皮层双向连接，核心支持工作记忆、执行控制与情绪决策"),
    "Allen_reuniens_nucleus_medioventral_nucleus_of_thalamus": ("丘脑连合核 (Reuniens)", "#38BDF8", "连接内侧前额叶与海马的关键中线核团，调控记忆巩固与切换"),
    "Allen_lateral_posterior_nucleus_of_thalamus": ("丘脑外侧后核 (LP)", "#0284C7", "与顶叶联合皮层投射，参与多模态体感与空间视觉整合"),
    "Allen_pulvinar_of_thalamus": ("丘脑枕 (Pulvinar)", "#0369A1", "丘脑最大联合核团，调控视觉选择性注意与皮层间高效通信"),
    "Allen_ventral_anterior_nucleus_of_thalamus": ("丘脑腹前核 (VA)", "#0EA5E9", "接收基底节输出并投射至前运动皮层，参与运动规划与起始"),
    "Allen_ventral_lateral_nucleus_of_thalamus": ("丘脑腹外侧核 (VL)", "#06B6D4", "接收小脑与基底节输出投射至初级运动皮层，协调精准运动执行"),
    "Allen_ventral_posterior_lateral_nucleus": ("丘脑腹后外侧核 (VPL)", "#0891B2", "躯干与四肢触觉、本体觉及痛温觉传至体感皮层的主中继核"),
    "Allen_ventral_posterior_medial_nucleus": ("丘脑腹后内侧核 (VPM)", "#0E7490", "头面部感觉与味觉信号上传至初级体感皮层的主中继核"),
    "Allen_dorsal_lateral_geniculate_nucleus": ("外侧膝状体 (LGN)", "#4F46E5", "视觉丘脑中继站，将视网膜信号按视野拓扑精准投射至初级视皮层"),
    "Allen_medial_geniculate_nuclei": ("内侧膝状体 (MGN)", "#6366F1", "听觉丘脑中继站，将下丘听觉信号按频率拓扑投射至颞横回"),
    "Allen_centromedian_nucleus_of_thalamus": ("丘脑中央中核 (CM)", "#7C3AED", "板内核群核心，调节皮层觉醒水平、注意唤醒与运动环路反馈"),
    "Allen_parafascicular_nucleus_of_thalamus": ("丘脑束旁核 (Pf)", "#8B5CF6", "板内核群成员，参与痛觉情感加工、觉醒维持与行为灵活性"),
    "Allen_midline_nuclear_complex": ("丘脑中线核群", "#A78BFA", "紧邻第三脑室壁，调控警觉状态、应激唤醒与边缘系统联络"),
    "Allen_pineal_body": ("松果体", "#818CF8", "分泌褪黑素的内分泌结构，受光照调控主导人体昼夜睡眠-觉醒节律"),
    "Allen_hypothalamus": ("下丘脑主体", "#0284C7", "自主神经、体温、摄食、情绪与神经内分泌的全身内稳态总控中心"),
    "Allen_preoptic_region_of_HTH": ("下丘脑视前区", "#0EA5E9", "调控核心体温恒定、慢波睡眠启动与性激素内分泌节律"),
    "Allen_supraoptic_region_of_HTH": ("下丘脑视上区", "#38BDF8", "含视交叉上核与视上核，主导生物钟节律及抗利尿激素分泌"),
    "Allen_tuberal_region_of_HTH": ("下丘脑结节区", "#0369A1", "调控能量代谢、饱腹感摄食行为与垂体前叶激素释放"),
    "Allen_zona_incerta": ("未定带", "#FB923C", "丘脑腹侧抑制性调节带，参与多感觉门控、防御与运动协调"),
    "Allen_pretectal_region": ("顶盖前区", "#14B8A6", "位于中脑与间脑交界，负责瞳孔对光反射与视觉昼夜节律调节"),
    "Allen_substantia_nigra": ("黑质", "#EA580C", "中脑多巴胺能神经元核心基地，调控自主运动起始与奖赏强化"),
    "Allen_red_nucleus": ("红核", "#DC2626", "中脑运动协调核团，参与上肢肌张力调节与小脑-脊髓运动反馈"),
    # Ventricles & Corpus Callosum (14 bases)
    "Allen_corpus_callosum": ("胼胝体", "#38BDF8", "脑内最大白质联合纤维束，实现左右大脑半球间高速信息同步"),
    "Allen_anterior_commissure": ("前连合", "#0EA5E9", "连接左右颞叶前部、杏仁核与嗅觉结构的横向联合纤维束"),
    "VH_M_optic_chiasm": ("视交叉", "#7DD3FC", "双侧视神经鼻侧纤维交叉汇合处，实现双眼视野整合传导"),
    "Allen_optic_tract": ("视束", "#38BDF8", "自视交叉向后延伸至外侧膝状体，传导对侧半视野视觉纤维"),
    "Allen_optic_radiation": ("视辐射", "#0284C7", "自外侧膝状体扇形投射至枕叶初级视皮层的视觉白质纤维束"),
    "Allen_anterior_horn_of_lateral_ventricle": ("侧脑室前角", "#67E8F9", "伸入额叶的侧脑室前部腔隙，充盈脑脊液并缓冲颅内压"),
    "Allen_body_of_lateral_ventricle": ("侧脑室中央部", "#22D3EE", "位于胼胝体下方、丘脑与尾状核上方的侧脑室主腔"),
    "Allen_atrium_of_lateral_ventricle": ("侧脑室三角区", "#06B6D4", "侧脑室中央部、后角与下角交汇膨大处，富含脉络丛分泌脑脊液"),
    "Allen_posterior_horn_of_lateral_ventricle": ("侧脑室后角", "#0891B2", "向后伸入枕叶的侧脑室腔隙，参与脑脊液循环与缓冲保护"),
    "Allen_inferior_horn_of_lateral_ventricle": ("侧脑室下角", "#0E7490", "向下前伸入颞叶、紧贴海马与杏仁核的侧脑室弧形腔隙"),
    "Allen_third_ventricle": ("第三脑室", "#A5F3FC", "位于左右丘脑与下丘脑之间的狭长中线脑脊液腔"),
    "Allen_cerebral_aqueduct": ("中脑导水管", "#22D3EE", "穿行于中脑内的细长管道，连接第三脑室与第四脑室"),
    "Allen_fourth_ventricle": ("第四脑室", "#67E8F9", "位于脑桥延髓背面与小脑腹面之间的菱形脑脊液腔"),
    "Allen_central_canal_of_medulla_oblongata": ("延髓中央管", "#06B6D4", "第四脑室向下延续至脊髓中央管的脑脊液中线通路"),
}


def build_allen_atlas_regions() -> list[dict[str, object]]:
    """Return 105 atlas region entries (0=Medial Wall, 1..52=LH, 53..104=RH)."""
    regions: list[dict[str, object]] = [
        {
            "id": 0,
            "code": "unknown",
            "name": "内侧壁",
            "name_en": "Medial Wall",
            "lobe": "内侧壁",
            "hemi": "both",
            "color": "#CBD5E1",
            "func": "半球内侧非皮层结构",
            "elec": "",
        }
    ]
    n_base = len(CORTEX_STRUCTURES)
    for hemi, prefix, suffix, offset, elec_key in (
        ("lh", "左", "-lh", 1, "elec_lh"),
        ("rh", "右", "-rh", 1 + n_base, "elec_rh"),
    ):
        for idx, item in enumerate(CORTEX_STRUCTURES):
            regions.append(
                {
                    "id": offset + idx,
                    "code": f"{item['base']}{suffix}",
                    "name": f"{prefix}{item['name_zh']}",
                    "name_en": f"{item['name_en']} ({hemi.upper()})",
                    "lobe": item["lobe"],
                    "hemi": hemi,
                    "color": item["color"],
                    "func": item["func"],
                    "elec": item[elec_key],
                }
            )
    return regions


def classify_deep_group(name: str) -> str | None:
    """Classify non-cortex/non-hindbrain GLB mesh into a deep explorer group."""
    lo = name.lower()
    if any(k in lo for k in _SKIP_DEEP_KW):
        return None
    if any(k in lo for k in _VENTRICLE_CC_KW):
        return "ventricles_cc"
    if any(k in lo for k in _LIMBIC_DEEP_KW):
        return "limbic"
    return "thalamus_bg"


def describe_deep_structure(name: str, group: str, region_id: int) -> dict[str, object]:
    """Build display metadata for a deep subcortical GLB structure."""
    hemi = "lh" if name.endswith("_L") else ("rh" if name.endswith("_R") else "both")
    hemi_prefix = "左" if hemi == "lh" else ("右" if hemi == "rh" else "")
    clean = name[:-2] if hemi != "both" else name
    clean_en = clean.replace("Allen_", "").replace("VH_M_", "").replace("_", " ").title()
    if clean not in DEEP_STRUCTURE_SPECS:
        raise KeyError(f"Missing deep structure catalog entry for {clean}")
    zh_name, color, func = DEEP_STRUCTURE_SPECS[clean]

    group_names = {"limbic": "边缘/情绪记忆系统", "thalamus_bg": "丘脑与基底节核团", "ventricles_cc": "胼胝体与脑室系统"}
    return {
        "id": region_id,
        "code": name,
        "name": f"{hemi_prefix}{zh_name}",
        "name_en": f"{clean_en} ({hemi.upper()})" if hemi != "both" else clean_en,
        "group": group,
        "group_name": group_names.get(group, group),
        "hemi": hemi,
        "color": color,
        "func": func,
    }


_HINDBRAIN_NAMES = {
    "cerebellar_vermis": ("小脑蚓部", "#14B8A6", "连接两侧小脑半球并参与姿势与协调调节"),
    "paravermis_of_cerebellum": ("小脑旁蚓部", "#0D9488", "参与肢体运动协调与感觉运动校正"),
    "lateral_hemisphere_of_cerebellum": ("小脑外侧半球", "#2DD4BF", "参与运动计划、时序与运动学习"),
    "superior_colliculus": ("上丘", "#F59E0B", "参与视觉定向和眼头运动反射"),
    "inferior_colliculus": ("下丘", "#D97706", "参与听觉信息的中脑中继与整合"),
    "crus_cerebri": ("大脑脚底", "#FB923C", "中脑内下行运动纤维通路区域"),
    "superior_cerebellar_peduncle_brachium_conjunctivum": ("小脑上脚", "#059669", "小脑深部输出的重要连接通路"),
    "middle_cerebellar_peduncle": ("小脑中脚", "#10B981", "脑桥至小脑的主要输入纤维通路"),
    "inferior_cerebellar_peduncle": ("小脑下脚", "#34D399", "连接延髓、脊髓与小脑的纤维通路"),
    "basilar_part_of_pons": ("脑桥基底部", "#0EA5E9", "含有连接大脑皮层与小脑的脑桥核及纤维"),
    "pontine_tegmentum": ("脑桥被盖", "#38BDF8", "脑桥内包含多类核团与上行通路的区域"),
    "pyramidal_part_of_medulla_oblongata": ("延髓锥体", "#2563EB", "包含重要下行皮质脊髓纤维"),
    "tegmentum_of_medulla_oblongata": ("延髓被盖", "#60A5FA", "延髓内包含多类核团及上行通路的区域"),
    "inferior_olive": ("下橄榄核", "#4F46E5", "向小脑提供运动学习相关的攀缘纤维输入"),
    "midbrain_tegmentum": ("中脑被盖", "#FBBF24", "包含多类中脑核团及上行通路的区域"),
}


def describe_hindbrain_structure(name: str, region_id: int) -> dict[str, object]:
    """Build educational metadata for an individual cerebellum/brainstem mesh."""
    hemi = "lh" if name.endswith("_L") else ("rh" if name.endswith("_R") else "both")
    clean = name[:-2] if hemi != "both" else name
    code = clean.removeprefix("Allen_").lower()
    clean_en = clean.removeprefix("Allen_").replace("_", " ").title()
    if "cerebell" in code:
        group, group_name, fb_col = "cerebellum", "小脑", "#14B8A6"
    elif any(term in code for term in ("colliculus", "midbrain", "crus_cerebri")):
        group, group_name, fb_col = "midbrain", "中脑", "#F59E0B"
    else:
        group, group_name, fb_col = "brainstem", "脑桥与延髓", "#0EA5E9"
    zh_name, color, func = _HINDBRAIN_NAMES.get(code, (clean_en, fb_col, "来源模型未提供科普说明"))
    hemi_prefix = {"lh": "左", "rh": "右"}.get(hemi, "")
    return {
        "id": region_id,
        "code": name,
        "name": f"{hemi_prefix}{zh_name}",
        "name_en": f"{clean_en} ({hemi.upper()})" if hemi != "both" else clean_en,
        "group": group,
        "group_name": group_name,
        "hemi": hemi,
        "color": color,
        "func": func,
    }


PROCRUSTES_LANDMARK_PAIRS: list[tuple[str, str]] = [
    ("Allen_superior_frontal_gyrus", "superiorfrontal"),
    ("Allen_precentral_gyrus", "precentral"),
    ("Allen_postcentral_gyrus", "postcentral"),
    ("Allen_supramarginal_gyrus", "supramarginal"),
    ("Allen_precuneus", "precuneus"),
    ("Allen_cuneus", "cuneus"),
    ("Allen_lingual_gyrus_medial_occipitotemporal_gyrus", "lingual"),
    ("Allen_superior_temporal_gyrus", "superiortemporal"),
    ("Allen_middle_temporal_gyrus", "middletemporal"),
    ("Allen_inferior_temporal_gyrus", "inferiortemporal"),
    ("Allen_temporal_pole", "temporalpole"),
    ("Allen_inferior_frontal_gyrus_triangular_part", "parstriangularis"),
    ("Allen_inferior_frontal_gyrus_opercular_part", "parsopercularis"),
    ("Allen_lateral_orbital_gyrus", "lateralorbitofrontal"),
    ("Allen_medial_orbital_gyrus", "medialorbitofrontal"),
    ("Allen_long_insular_gyri", "insula"),
]
