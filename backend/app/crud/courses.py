"""Database access for courses."""

from typing import List, Optional

from sqlmodel import Session, func, select

from app.models import Course


def create_course(
    session: Session,
    name: str,
    description: Optional[str] = None,
    parent_id: Optional[int] = None,
    sort_order: Optional[int] = None,
) -> Course:
    """Create a new course. Auto-assigns sort_order at end of siblings if not provided."""
    if sort_order is None:
        max_order = session.exec(
            select(func.coalesce(func.max(Course.sort_order), -1))
            .where(Course.parent_id == parent_id)
        ).one()
        sort_order = max_order + 1
    course = Course(name=name, description=description, parent_id=parent_id, sort_order=sort_order)
    session.add(course)
    session.commit()
    session.refresh(course)
    return course


def get_course(session: Session, course_id: int) -> Optional[Course]:
    """Get course by ID"""
    return session.get(Course, course_id)


def get_all_courses(session: Session) -> List[Course]:
    """Get all courses ordered by sort_order, then name"""
    statement = select(Course).order_by(Course.sort_order, Course.name)
    return list(session.exec(statement).all())


def update_course(
    session: Session,
    course_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
    parent_id: object = None,
    sort_order: Optional[int] = None,
) -> Optional[Course]:
    """Update a course. Pass parent_id=0 to clear the parent."""
    course = session.get(Course, course_id)
    if course:
        if name is not None:
            course.name = name
        if description is not None:
            course.description = description
        if parent_id is not None:
            course.parent_id = parent_id if parent_id != 0 else None
        if sort_order is not None:
            course.sort_order = sort_order
        session.add(course)
        session.commit()
        session.refresh(course)
    return course


def delete_course(session: Session, course_id: int) -> bool:
    """Delete a course (re-parents children to this course's parent)."""
    course = session.get(Course, course_id)
    if course:
        children = list(
            session.exec(select(Course).where(Course.parent_id == course_id)).all()
        )
        for child in children:
            child.parent_id = course.parent_id
            session.add(child)
        session.delete(course)
        session.commit()
        return True
    return False
