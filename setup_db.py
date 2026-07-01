#!/usr/bin/env python3
"""
Database Setup Script
Creates all tables and optionally seeds initial data for the AI Interview application.
"""

import sys
import os
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent))

def setup_database():
    """Initialize database and create all tables"""
    print("🔧 Setting up database...")
    
    try:
        from backend.config.db import init_db, engine, Base
        from backend.config import models  # Import models to register them
        
        # Drop all tables (use with caution!)
        if '--reset' in sys.argv:
            print("⚠️  Dropping all existing tables...")
            Base.metadata.drop_all(bind=engine)
            print("✅ All tables dropped")
        
        # Create all tables
        print("📊 Creating database tables...")
        init_db()
        print("✅ Database tables created successfully!")
        
        # List created tables
        from sqlalchemy import inspect
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        print(f"\n📋 Created tables: {', '.join(tables)}")
        
        return True
        
    except Exception as e:
        print(f"❌ Database setup failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def seed_test_data():
    """Seed database with test data"""
    print("\n🌱 Seeding test data...")
    
    try:
        from backend.config.db import SessionLocal
        from backend.config.models import User
        from backend.services.token_service import hash_password
        from datetime import datetime
        
        db = SessionLocal()
        
        # Check if test user exists
        existing = db.query(User).filter(User.email == "test@example.com").first()
        if existing:
            print("ℹ️  Test user already exists, skipping seed")
            db.close()
            return True
        
        # Create test user
        test_user = User(
            name="Test User",
            email="test@example.com",
            password=hash_password("password123"),
            is_verified=True,
            avatar="",
            total_interviews=0,
            avg_score=0.0
        )
        
        db.add(test_user)
        db.commit()
        
        print("✅ Test data seeded successfully!")
        print("\n📝 Test credentials:")
        print("   Email: test@example.com")
        print("   Password: password123")
        
        db.close()
        return True
        
    except Exception as e:
        print(f"❌ Seeding failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def check_env():
    """Check if .env file exists and has required variables"""
    print("🔍 Checking environment configuration...")
    
    env_file = Path(__file__).parent / ".env"
    env_example = Path(__file__).parent / ".env.example"
    
    if not env_file.exists():
        print("⚠️  .env file not found!")
        if env_example.exists():
            print(f"ℹ️  Please copy .env.example to .env and configure it:")
            print(f"   cp .env.example .env")
        return False
    
    # Load and check required variables
    from dotenv import load_dotenv
    load_dotenv()
    
    required_vars = [
        "DATABASE_URL",
        "GROQ_API_KEY",
        "JWT_SECRET",
        "JWT_REFRESH_SECRET"
    ]
    
    missing = []
    for var in required_vars:
        if not os.getenv(var):
            missing.append(var)
    
    if missing:
        print(f"⚠️  Missing required environment variables: {', '.join(missing)}")
        return False
    
    print("✅ Environment configuration looks good!")
    return True

def test_connection():
    """Test database connection"""
    print("\n🔌 Testing database connection...")
    
    try:
        from backend.config.db import engine
        from sqlalchemy import text
        
        with engine.connect() as conn:
            result = conn.execute(text("SELECT version();"))
            version = result.fetchone()[0]
            print(f"✅ Connected to PostgreSQL!")
            print(f"   Version: {version.split(',')[0]}")
        
        return True
        
    except Exception as e:
        print(f"❌ Connection failed: {e}")
        print("\nℹ️  Make sure PostgreSQL is running:")
        print("   - Docker: docker-compose up -d db")
        print("   - Local: Check PostgreSQL service status")
        return False

def main():
    """Main setup routine"""
    print("=" * 60)
    print("🚀 AI Interview Agent - Database Setup")
    print("=" * 60)
    print()
    
    # Check environment
    if not check_env():
        print("\n❌ Setup aborted due to missing configuration")
        sys.exit(1)
    
    # Test connection
    if not test_connection():
        print("\n❌ Setup aborted due to connection failure")
        sys.exit(1)
    
    # Setup database
    if not setup_database():
        print("\n❌ Setup failed")
        sys.exit(1)
    
    # Seed test data if requested
    if '--seed' in sys.argv:
        if not seed_test_data():
            print("\n⚠️  Setup completed but seeding failed")
            sys.exit(1)
    
    print("\n" + "=" * 60)
    print("✨ Database setup completed successfully!")
    print("=" * 60)
    print("\n🎯 Next steps:")
    print("   1. Start the application: uvicorn backend.server:app --reload")
    print("   2. Visit: http://localhost:8000")
    print("   3. Check API docs: http://localhost:8000/docs")
    print()

if __name__ == "__main__":
    if '--help' in sys.argv or '-h' in sys.argv:
        print("Database Setup Script")
        print("\nUsage:")
        print("  python setup_db.py              # Create tables")
        print("  python setup_db.py --seed       # Create tables and seed test data")
        print("  python setup_db.py --reset      # Drop and recreate tables (⚠️  deletes all data)")
        print("  python setup_db.py --help       # Show this help")
        sys.exit(0)
    
    main()
