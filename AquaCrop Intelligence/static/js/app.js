document.addEventListener('DOMContentLoaded', () => {
  const detectButton = document.getElementById('detect-location');
  if (detectButton) {
    detectButton.addEventListener('click', () => {
      const status = document.getElementById('gps-status');
      if (!navigator.geolocation) {
        status.textContent = 'This browser does not support GPS location. Enter the field location manually.';
        return;
      }
      status.textContent = 'Waiting for your permission and location…';
      navigator.geolocation.getCurrentPosition(
        (position) => {
          document.getElementById('latitude').value = position.coords.latitude.toFixed(6);
          document.getElementById('longitude').value = position.coords.longitude.toFixed(6);
          status.textContent = 'Coordinates received from your device. Save the field to use them for weather.';
        },
        (error) => {
          const messages = {
            1: 'Location permission was denied. You can enter the location manually.',
            2: 'Your location could not be determined. Try again or enter it manually.',
            3: 'Location request timed out. Try again or enter it manually.',
          };
          status.textContent = messages[error.code] || 'Location unavailable. Enter the location manually.';
        },
        { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 },
      );
    });
  }

  const chatToggle = document.getElementById('krishi-toggle');
  const chatPanel = document.getElementById('krishi-panel');
  if (chatToggle && chatPanel) {
    chatToggle.addEventListener('click', () => {
      const willOpen = chatPanel.classList.contains('d-none');
      chatPanel.classList.toggle('d-none');
      chatToggle.setAttribute('aria-expanded', String(willOpen));
    });
    document.getElementById('krishi-close').addEventListener('click', () => {
      chatPanel.classList.add('d-none');
      chatToggle.setAttribute('aria-expanded', 'false');
    });
    const chatForm = document.getElementById('krishi-form');
    chatForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const input = document.getElementById('krishi-input');
      const messages = document.getElementById('krishi-messages');
      const message = input.value.trim();
      if (!message) return;
      const userMessage = document.createElement('div');
      userMessage.className = 'krishi-message krishi-user-message';
      userMessage.textContent = message;
      messages.appendChild(userMessage);
      input.value = '';
      const reply = document.createElement('div');
      reply.className = 'krishi-message';
      reply.textContent = 'Checking the available field information…';
      messages.appendChild(reply);
      messages.scrollTop = messages.scrollHeight;
      try {
        const response = await fetch('/api/krishimitra', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            message,
            language: document.getElementById('krishi-language').value,
            field_id: document.getElementById('krishi-widget').dataset.fieldId || null,
          }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'The assistant could not answer right now.');
        reply.textContent = `${data.answer} (${data.assistant_mode})`;
      } catch (error) {
        reply.textContent = error.message || 'The assistant is unavailable. Please try again.';
      }
      messages.scrollTop = messages.scrollHeight;
    });
  }

  const speakButton = document.getElementById('speak-analysis');
  if (speakButton) {
    speakButton.addEventListener('click', () => {
      const summary = speakButton.dataset.summary || 'Water quality summary ready.';
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(summary);
        utterance.lang = 'en-US';
        window.speechSynthesis.speak(utterance);
      }
    });
  }

  const qualityChart = document.getElementById('qualityChart');
  if (qualityChart) {
    const ctx = qualityChart.getContext('2d');
    const labels = JSON.parse(qualityChart.dataset.labels || '[]');
    const values = JSON.parse(qualityChart.dataset.values || '[]');
    new Chart(ctx, {
      type: 'bar',
      data: {
        labels,
        datasets: [{
          label: 'TDS (mg/L)',
          data: values,
          backgroundColor: 'rgba(58, 161, 216, 0.7)',
          borderRadius: 8,
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: {
            beginAtZero: false,
            title: { display: true, text: 'TDS' }
          }
        }
      }
    });
  }

  const levelChart = document.getElementById('levelChart');
  if (levelChart) {
    const ctx = levelChart.getContext('2d');
    const labels = JSON.parse(levelChart.dataset.labels || '[]');
    const values = JSON.parse(levelChart.dataset.values || '[]');
    new Chart(ctx, {
      type: 'line',
      data: {
        labels,
        datasets: [{
          label: 'Water level',
          data: values,
          borderColor: '#126b3d',
          backgroundColor: 'rgba(18, 107, 61, 0.12)',
          tension: 0.35,
          fill: true,
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: {
            beginAtZero: true,
            min: 0,
            max: 100,
            title: { display: true, text: 'Water level (%)' }
          }
        }
      }
    });
  }

  const statewatchChart = document.getElementById('statewatchChart');
  if (statewatchChart) {
    const values = JSON.parse(statewatchChart.dataset.values || '[]');
    new Chart(statewatchChart.getContext('2d'), {
      type: 'bar',
      data: {
        labels: ['Temperature (°C)', 'Sample rainfall (mm)', 'Rain probability (%)'],
        datasets: [{ label: 'SAMPLE / DEMO DATA', data: values, backgroundColor: ['#e68a32', '#3aa1d8', '#126b3d'], borderRadius: 8 }],
      },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
    });
  }
});
