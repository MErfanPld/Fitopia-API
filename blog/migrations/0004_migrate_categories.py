from django.db import migrations


def convert_categories(apps, schema_editor):
    db = schema_editor.connection.alias
    articles = apps.get_model("blog", "Article").objects.using(db)
    categories = apps.get_model("blog", "Category").objects.using(db)
    for name in articles.order_by().values_list("old_category", flat=True).distinct():
        category, _ = categories.get_or_create(name=name.strip() or "عمومی")
        articles.filter(old_category=name).update(category_id=category.pk)


def restore_names(apps, schema_editor):
    db = schema_editor.connection.alias
    articles = apps.get_model("blog", "Article").objects.using(db)
    for category in apps.get_model("blog", "Category").objects.using(db):
        articles.filter(category_id=category.pk).update(old_category=category.name)


class Migration(migrations.Migration):
    dependencies = [("blog", "0003_blog_categories_tags")]
    operations = [migrations.RunPython(convert_categories, restore_names)]
