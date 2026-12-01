/* MaVis - manuscript submission form */
(function () {
  'use strict';

  // Paste your Google Apps Script web app URL here (it ends with /exec)
  var SCRIPT_URL = 'https://script.googleusercontent.com/macros/echo?user_content_key=AUkAhnQe4vgA9prrV90VatIU6HTQX8nZDTEfnHwfsnwrKJM2cql4HdL6slVYUqwXHirT2F-tlZDx21o5hgCzcXFlgXE7bwnsOpK2l1_HjjfC-yd45clqV03LiHS6r4A-A2pYq7E5rUqsDh4Qf2CRwZb77VNfJkhze-4thSAMhwftDSewpKQX4iA10wwffSa7ZjTqao78hOq8DdKAq_y6xeFG4kGZZPozse_usaPnYGk2ZgWDd0b_n-fkyUdnMCodpwoOARyTsymt6KGqi6Fivli1Winmoe5PmQ&lib=Ms3cqmTiR4Yq8TySmoU1vyDEXzMQOmQZI';

  var FALLBACK_EMAIL = 'mavis.journal.editor@gmail.com';
  var MAX_MANUSCRIPT = 10 * 1024 * 1024;
  var MAX_COVER = 5 * 1024 * 1024;
  var ALLOWED = ['pdf', 'doc', 'docx'];

  var form = document.getElementById('submission-form');
  if (!form) return;
  var box = document.getElementById('submit-status');
  var button = form.querySelector('button[type="submit"]');

  function show(kind, text) {
    box.className = 'form-status ' + kind;
    box.textContent = text;
  }

  function extOf(name) {
    var i = name.lastIndexOf('.');
    return i < 0 ? '' : name.slice(i + 1).toLowerCase();
  }

  function fileProblem(file, max, label) {
    if (ALLOWED.indexOf(extOf(file.name)) === -1) return label + ' must be a PDF, DOC or DOCX file.';
    if (file.size === 0) return label + ' is empty.';
    if (file.size > max) return label + ' is larger than ' + (max / 1048576) + ' MB.';
    return '';
  }

  function readFile(file) {
    return new Promise(function (resolve, reject) {
      var r = new FileReader();
      r.onload = function () { resolve({ name: file.name, data: String(r.result).split(',')[1] }); };
      r.onerror = function () { reject(new Error('read')); };
      r.readAsDataURL(file);
    });
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var f = form.elements;

    if (SCRIPT_URL.indexOf('http') !== 0) {
      show('error', 'The form is not connected yet. Please email your manuscript to ' + FALLBACK_EMAIL + '.');
      return;
    }

    var phone = f.phone.value.trim();
    if (!/^[0-9 +()\-]{7,25}$/.test(phone) || phone.replace(/\D/g, '').length < 7) {
      show('error', 'Please enter a valid phone number.');
      return;
    }

    var manuscript = f.manuscript.files[0];
    var cover = f.cover.files[0];
    var problem = fileProblem(manuscript, MAX_MANUSCRIPT, 'Manuscript') ||
                  (cover ? fileProblem(cover, MAX_COVER, 'Cover letter') : '');
    if (problem) { show('error', problem); return; }

    button.disabled = true;
    show('info', 'Uploading your manuscript. Please keep this page open...');

    Promise.all([readFile(manuscript), cover ? readFile(cover) : Promise.resolve(null)])
      .then(function (files) {
        var payload = {
          name: f.name.value, email: f.email.value, phone: phone,
          institution: f.institution.value, title: f.title.value,
          website: f.website.value,                    // honeypot, must stay empty
          declaration: f.declaration.checked,
          manuscript: files[0], cover: files[1]
        };
        var ctrl = new AbortController();
        var timer = setTimeout(function () { ctrl.abort(); }, 180000);
        // No custom headers: keeps this a "simple" request so the browser does not block it
        return fetch(SCRIPT_URL, { method: 'POST', body: JSON.stringify(payload), signal: ctrl.signal })
          .then(function (r) { clearTimeout(timer); return r.json(); });
      })
      .then(function (res) {
        if (res.ok) {
          form.reset();
          show('ok', 'Manuscript received' + (res.ref ? ' (reference ' + res.ref + ')' : '') +
            '. A confirmation email is on its way to you. We will get back to you within 2 weeks.');
        } else {
          show('error', res.message || 'Submission failed. Please try again.');
        }
      })
      .catch(function () {
        show('error', 'We could not confirm your submission. Please check your inbox (and spam folder) for a confirmation email before trying again, or email ' + FALLBACK_EMAIL + '.');
      })
      .then(function () { button.disabled = false; });
  });
})();