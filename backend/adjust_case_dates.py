#!/usr/bin/env python3
"""
调整案例创建时间，使概览统计中的趋势图有更好的展示效果
将案例分散到过去30天内
"""

import sqlite3
from datetime import datetime, timedelta
import random

def adjust_case_dates():
    conn = sqlite3.connect('cases.db')
    cursor = conn.cursor()
    
    # 获取所有案例
    cursor.execute('SELECT id FROM cases ORDER BY created_at ASC')
    cases = cursor.fetchall()
    
    if not cases:
        print("❌ 数据库中没有案例")
        return
    
    total_cases = len(cases)
    print(f"📊 共有 {total_cases} 个案例需要调整")
    
    # 计算时间范围：过去6个月
    end_date = datetime.now()
    start_date = end_date - timedelta(days=180)  # 6个月
    
    # 为每个案例分配一个随机但均匀分布的时间
    # 确保每个月都有案例，形成趋势
    adjusted_count = 0
    
    for idx, (case_id,) in enumerate(cases):
        # 计算该案例应该在哪个月（均匀分布到过去6个月）
        month_offset = int((idx / total_cases) * 6)
        
        # 在该月内随机选择一个日期
        target_month = end_date.replace(day=1) - timedelta(days=30*month_offset)
        day_in_month = random.randint(1, 28)  # 避免月末问题
        
        # 随机选择小时和分钟（工作时间优先）
        hour = random.choice([9, 10, 11, 14, 15, 16, 17])
        minute = random.randint(0, 59)
        second = random.randint(0, 59)
        
        new_datetime = target_month.replace(day=day_in_month, hour=hour, minute=minute, second=second)
        
        # 更新数据库
        cursor.execute(
            'UPDATE cases SET created_at = ?, upload_time = ? WHERE id = ?',
            (new_datetime.strftime('%Y-%m-%d %H:%M:%S'),
             new_datetime.strftime('%Y-%m-%d %H:%M:%S'),
             case_id)
        )
        adjusted_count += 1
    
    conn.commit()
    
    # 验证调整结果
    cursor.execute('''
        SELECT strftime('%Y-%m', created_at) as month, COUNT(*) as count 
        FROM cases 
        GROUP BY strftime('%Y-%m', created_at)
        ORDER BY month DESC
    ''')
    stats = cursor.fetchall()
    
    print(f"\n✅ 成功调整 {adjusted_count} 个案例的时间")
    print("\n调整后的案例分布（按月）:")
    print("-" * 60)
    
    total = 0
    for stat in stats:
        bar = "█" * stat[1]
        print(f"{stat[0]}: {stat[1]:2d} 个案例 {bar}")
        total += stat[1]
    
    print("-" * 60)
    print(f"总计: {total} 个案例")
    print(f"覆盖月份: {len(stats)} 个月")
    
    conn.close()
    print("\n✨ 完成！现在趋势图会有更好的展示效果")

if __name__ == '__main__':
    adjust_case_dates()
