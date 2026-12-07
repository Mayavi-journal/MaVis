/* MaVis - "Become a Reviewer" form */
(function () {
  'use strict';

  // Paste the Web app URL of your NEW "MaVis Admin API" Apps Script here (it ends with /exec)
  var API_URL = 'https://script.google.com/macros/s/AKfycbwbmB6nCyqwHMqhgjVHbKF4YSzqXW6FBc4gMOvAryjTPsrn0cNlZyHoF5d8rb_0U0iH/exec';

  var FALLBACK_EMAIL = 'mavis.journal.editor@gmail.com';

  var form = document.getElementById('reviewer-form');
  if (!form) return;
  var box = document.getElementById('reviewer-status');
  var button = form.querySelector('button[type="submit"]');

  function show(kind, text) {
    box.className = 'form-status ' + kind;
    box.textContent = text;
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var f = form.elements;

    if (API_URL.indexOf('http') !== 0) {
      show('error', 'The form is not connected yet. Please email your details to ' + FALLBACK_EMAIL + '.');
      return;
    }
    var phone = f.phone.value.trim();
    if (phone && (!/^[0-9 +()\-]{7,25}$/.test(phone) || phone.replace(/\D/g, '').length < 7)) {
      show('error', 'Please enter a valid phone number or leave it empty.');
      return;
    }
    var profile = f.profile_url.value.trim();
    if (profile && !/^https?:\/\//i.test(profile)) {
      show('error', 'The profile link must start with http:// or https://');
      return;
    }

    button.disabled = true;
    show('info', 'Sending your details...');

    var payload = {
      action: 'register_reviewer',
      name: f.name.value, email: f.email.value, phone: phone,
      institution: f.institution.value, designation: f.designation.value,
      expertise: f.expertise.value, profile_url: profile,
      website: f.website.value,                     // honeypot, must stay empty
      consent: f.consent.checked
    };
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, 60000);
    // No custom headers: keeps this a "simple" request so the browser does not block it
    fetch(API_URL, { method: 'POST', body: JSON.stringify(payload), signal: ctrl.signal })
      .then(function (r) { clearTimeout(timer); return r.json(); })
      .then(function (res) {
        if (res.ok) {
          form.reset();
          show('ok', 'Thank you. Your registration has been received. The editorial office will review it and contact you by email.');
        } else {
          show('error', res.message || 'Registration failed. Please try again.');
        }
      })
      .catch(function () {
        show('error', 'We could not confirm your registration. Please try again, or email ' + FALLBACK_EMAIL + '.');
      })
      .then(function () { button.disabled = false; });
  });
})();