from django import forms
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from gym_panel.models import GymOwnerTerms
from .decorators import platform_staff_required


class TermsForm(forms.Form):
    body = forms.CharField(label='متن قوانین و مقررات باشگاه‌داران', widget=forms.Textarea(attrs={
        'class': 'form-control', 'rows': 16, 'dir': 'rtl',
    }))


@platform_staff_required
@require_http_methods(['GET', 'POST'])
def gym_owner_terms(request):
    terms = GymOwnerTerms.objects.order_by('-id').first()
    form = TermsForm(request.POST or None, initial={'body': terms.body if terms else ''})
    if request.method == 'POST' and form.is_valid():
        body = form.cleaned_data['body'].strip()
        if not terms:
            GymOwnerTerms.objects.create(body=body)
        elif terms.body != body:
            terms.body = body
            terms.version += 1
            terms.save(update_fields=['body', 'version', 'updated_at'])
        messages.success(request, 'قوانین باشگاه‌داران ذخیره شد.')
        return redirect('platform_admin:gym_owner_terms')
    return render(request, 'platform_admin/gym_owner_terms.html', {'form': form, 'terms': terms})
