# -*- coding: utf-8 -*-
"""
test_core.py - 核心纯函数单元测试
覆盖：classify_reply / analyze_job / detect_direction / extract_resume_info
运行：python -m pytest test_core.py  或  python test_core.py
"""
import os
import sys
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS_DIR)

import server


class TestClassifyReply(unittest.TestCase):
    def test_self_intro(self):
        self.assertEqual(server.classify_reply("请简单介绍一下你自己"), "self_intro")

    def test_salary(self):
        self.assertEqual(server.classify_reply("你的期望薪资是多少？"), "salary")

    def test_onboard(self):
        self.assertEqual(server.classify_reply("你什么时候能到岗？"), "onboard")

    def test_skill(self):
        self.assertEqual(server.classify_reply("你会什么技术栈？"), "skill")

    def test_interview(self):
        self.assertEqual(server.classify_reply("方便约个时间面试吗？"), "interview")

    def test_generic_fallback(self):
        self.assertEqual(server.classify_reply("好的收到"), "generic")

    def test_empty_message(self):
        self.assertEqual(server.classify_reply(""), "generic")

    def test_none_message(self):
        self.assertEqual(server.classify_reply(None), "generic")


class TestDetectDirection(unittest.TestCase):
    def test_frontend_by_name(self):
        self.assertEqual(server.detect_direction("前端开发", ""), "frontend")

    def test_backend_by_name(self):
        self.assertEqual(server.detect_direction("Java后端", ""), "backend")

    def test_fullstack_by_name(self):
        self.assertEqual(server.detect_direction("全栈工程师", ""), "fullstack")

    def test_android_by_name(self):
        self.assertEqual(server.detect_direction("Android开发", ""), "android")

    def test_testing_by_name(self):
        self.assertEqual(server.detect_direction("测试工程师", ""), "testing")

    def test_by_jd_tech_words(self):
        self.assertEqual(server.detect_direction("工程师", "熟悉Vue React HTML"), "frontend")
        self.assertEqual(server.detect_direction("工程师", "Spring Boot MySQL Redis"), "backend")

    def test_unknown(self):
        self.assertEqual(server.detect_direction("产品经理", "负责产品设计"), "unknown")

    def test_java_not_javascript(self):
        d = server.detect_direction("工程师", "需要Java Spring Boot经验")
        self.assertEqual(d, "backend")


class TestAnalyzeJob(unittest.TestCase):
    def setUp(self):
        self.resume = {
            "skills": ["Java", "Spring Boot", "MySQL", "Vue", "JavaScript"],
            "soft_evidence": {"学习能力": ["华为ICT大赛三等奖"]},
        }

    def test_matched_skills(self):
        r = server.analyze_job("需要Java和Spring Boot开发经验", self.resume)
        self.assertIn("Java", r["matched"])
        self.assertIn("Spring Boot", r["matched"])

    def test_missed_skills(self):
        r = server.analyze_job("需要Kubernetes和Kafka经验", self.resume)
        self.assertIn("Kubernetes", r["missed"])
        self.assertIn("Kafka", r["missed"])

    def test_job_techs_extracted(self):
        r = server.analyze_job("熟练掌握Python和Docker", self.resume)
        self.assertIn("Python", r["job_techs"])
        self.assertIn("Docker", r["job_techs"])

    def test_has_jd_true(self):
        r = server.analyze_job("岗位职责：后端开发", self.resume)
        self.assertTrue(r["has_jd"])

    def test_has_jd_false(self):
        r = server.analyze_job("", self.resume)
        self.assertFalse(r["has_jd"])

    def test_empty_requirements(self):
        r = server.analyze_job("", self.resume)
        self.assertEqual(r["matched"], [])
        self.assertEqual(r["job_techs"], [])

    def test_soft_matched(self):
        r = server.analyze_job("要求学习能力强，能快速上手", self.resume)
        self.assertIn("学习能力", r["soft_matched"])

    def test_soft_missed(self):
        r = server.analyze_job("需要良好的沟通协作能力", self.resume)
        self.assertIn("沟通协作", r["soft_missed"])


class TestExtractResumeInfo(unittest.TestCase):
    def test_nonexistent_file_returns_defaults(self):
        info = server.extract_resume_info("/nonexistent/path/resume.docx")
        self.assertIsInstance(info, dict)
        self.assertIn("skills", info)
        self.assertIn("projects", info)
        self.assertIsInstance(info["skills"], list)

    def test_profile_defaults_loaded(self):
        info = server.extract_resume_info("/nonexistent/path/resume.docx")
        self.assertIn("name", info)
        self.assertIn("major", info)
        self.assertIn("grad_year", info)


class TestCheckCompanyScoring(unittest.TestCase):
    """公司查验评分逻辑（不发起真实网络请求，模拟缓存命中）"""

    def test_cache_returns_same_result(self):
        server._company_cache.clear()
        server._company_cache["测试公司A"] = {
            "score": 50, "advice": "谨慎投递",
            "risk_summary": "test", "reputation_summary": "test",
            "risk_hits": [], "reputation_hits": [],
            "_ts": __import__("time").time(),
        }
        r = server.check_company("测试公司A")
        self.assertEqual(r["score"], 50)

    def test_cache_expired(self):
        import time
        server._company_cache.clear()
        server._company_cache["测试公司B"] = {
            "score": 50, "advice": "谨慎投递",
            "risk_summary": "test", "reputation_summary": "test",
            "risk_hits": [], "reputation_hits": [],
            "_ts": time.time() - server._COMPANY_CACHE_TTL - 1,
        }
        # 过期后应重新查询（会调用 search_web），这里仅验证缓存不再命中
        # 由于 search_web 可能返回空，结果至少应包含必需字段
        r = server.check_company("测试公司B")
        self.assertIn("score", r)
        self.assertIn("advice", r)


if __name__ == "__main__":
    unittest.main(verbosity=2)
