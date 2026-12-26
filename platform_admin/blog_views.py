from django import forms
from django.contrib import messages
from django.db.models import Count, Q, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from blog.models import Article, Category, Tag
from .views import _paginate
from .decorators import platform_staff_required


class ArticleForm(forms.ModelForm):
    class Meta:
        model = Article
        fields = ("title", "slug", "category", "tags", "excerpt", "body", "cover",
                  "cover_alt", "seo_title", "meta_description", "published")
        widgets = {
            "tags": forms.CheckboxSelectMultiple(),
            "body": forms.Textarea(attrs={"rows": 14}),
            "excerpt": forms.Textarea(attrs={"rows": 3}),
            "meta_description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].disabled = bool(self.instance.published_at)
        self.fields["published"].help_text = "برای بازگرداندن مقاله به پیش‌نویس، انتشار عمومی را خاموش کنید."
        for field in self.fields.values():
            # A checkbox group renders a div, not a single input. Bootstrap's
            # form-check-input gives that div a fixed 1em width/height.
            if isinstance(field.widget, forms.CheckboxSelectMultiple):
                field.widget.attrs["class"] = "article-tag-choices"
            elif isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-check-input"
            else:
                field.widget.attrs["class"] = "form-control"

        self.fields["category"].widget.attrs["class"] = "form-select"

    def clean_cover(self):
        image = self.cleaned_data["cover"]
        if "cover" in self.files and image:
            if image.size > 5 * 1024 * 1024 or image.image.format not in {"JPEG", "PNG", "WEBP"}:
                raise forms.ValidationError("تصویر JPG، PNG یا WebP تا ۵ مگابایت انتخاب کنید.")
        return image


@platform_staff_required
def article_list(request):
    q = request.GET.get("q", "").strip()
    articles = Article.objects.select_related("category").prefetch_related("tags").order_by("-updated_at")
    return render(request, "platform_admin/articles.html", {
        "page_obj": _paginate(request, articles), "q": q,
    })


@platform_staff_required
@require_http_methods(["GET", "POST"])
def article_edit(request, pk=None):
    article = get_object_or_404(Article, pk=pk) if pk else Article()
    if not pk:
        article.created_by = request.user
        article.author = (request.user.full_name or "").strip() or "مدیر فیتوپیا"
    if request.method == "POST":
        form = ArticleForm(request.POST, request.FILES, instance=article)
    else:
        form = ArticleForm(instance=article)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "مقاله منتشر شد." if article.published else "پیش‌نویس ذخیره شد.")
        return redirect("platform_admin:article_list")
    return render(request, "platform_admin/article_form.html", {"form": form})


LABELS = {
    "categories": (Category, "دسته‌بندی‌ها", "folder"),
    "tags": (Tag, "برچسب‌ها", "tags"),
}


@platform_staff_required
@require_http_methods(["GET", "POST"])
def article_labels(request, kind, pk=None):
    model, title, icon = LABELS[kind]
    instance = get_object_or_404(model, pk=pk) if pk else None
    label_form = forms.modelform_factory(
        model, fields=["name"], widgets={"name": forms.TextInput(attrs={"class": "form-control"})}
    )
    form = label_form(request.POST if request.method == "POST" else None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تغییرات ذخیره شد.")
        return redirect("platform_admin:article_" + kind)
    labels = model.objects.annotate(total=Count("article")).order_by("name")
    return render(request, "platform_admin/article_labels.html", {
        "form": form, "title": title, "icon": icon, "page_obj": _paginate(request, labels),
        "list_url": "platform_admin:article_" + kind,
        "edit_url": "platform_admin:article_" + kind + "_edit",
        "delete_url": "platform_admin:article_" + kind + "_delete",
    })


@platform_staff_required
@require_POST
def article_label_delete(request, kind, pk):
    label = get_object_or_404(LABELS[kind][0], pk=pk)
    try:
        label.delete()
    except ProtectedError:
        messages.error(request, "ابتدا مقالات این دسته را به دسته دیگری منتقل کنید.")
    else:
        messages.success(request, "حذف شد.")
    return redirect("platform_admin:article_" + kind)


@platform_staff_required
@require_POST
def article_delete(request, pk):
    article = get_object_or_404(Article, pk=pk)
    article.delete()
    messages.success(request, "مقاله حذف شد.")
    return redirect("platform_admin:article_list")
